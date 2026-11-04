"""Matched held-out suffix prediction across checkpoints and context lengths.

Both checkpoints see precisely the same scored tokens. Short-trained weights are
also evaluated with longer attention windows (explicit zero-shot extrapolation).
"""

import argparse
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import statistics

import torch

from nanochat.checkpoint_manager import build_model
from nanochat.common import compute_init, compute_cleanup
from nanochat.dataset import list_parquet_files, parquets_iter_batched


def select_documents(tokenizer, max_length, count, seed):
    # Reservoir sample eligible documents from a bounded held-out prefix, not the
    # shortest documents or a separate sample for each condition.
    import random
    rng = random.Random(seed)
    documents, eligible = [], 0
    scanned = 0
    for batch in parquets_iter_batched("val"):
        for text in batch:
            scanned += 1
            tokens = tokenizer.encode(text, prepend=tokenizer.get_bos_token_id())
            if len(tokens) >= max_length + 1:
                eligible += 1
                record = dict(tokens=tokens[:max_length + 1],
                              text_sha256=hashlib.sha256(text.encode()).hexdigest(), row=scanned - 1)
                if len(documents) < count:
                    documents.append(record)
                else:
                    index = rng.randrange(eligible)
                    if index < count:
                        documents[index] = record
            if scanned >= 2000:
                break
        if scanned >= 2000:
            break
    if len(documents) < count:
        raise ValueError(f"Found only {len(documents)} held-out documents with >= {max_length + 1} tokens; requested {count}. Reduce --num-docs or supply longer validation documents.")
    return documents


def paired_stats(values):
    mean = statistics.mean(values)
    stderr = statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None
    return dict(mean=mean, standard_error=stderr,
                approximate_95pct_interval=[mean - 1.96 * stderr, mean + 1.96 * stderr] if stderr is not None else None)


@torch.inference_mode()
def evaluate(args):
    _, _, _, world_size, device = compute_init(args.device_type)
    if world_size != 1:
        raise ValueError("This paired evaluator is single-process; do not launch it with torchrun")
    conditions = []
    documents = None
    for checkpoint, step in zip(args.checkpoint_dirs, args.steps):
        model, tokenizer, meta = build_model(checkpoint, step, device, "eval")
        trained_length = meta["model_config"]["sequence_len"]
        if documents is None:
            documents = select_documents(tokenizer, max(args.lengths), args.num_docs, args.seed)
        if max(args.lengths) > model.rotary_seq_len:
            model.rotary_seq_len = max(args.lengths)
            model.cos, model.sin = model._precompute_rotary_embeddings(model.rotary_seq_len, model.config.n_embd // model.config.n_head)
        for length in args.lengths:
            # Resize attention windows, never the trained weights or RoPE frequencies.
            # This avoids silently capping checkpoint 1 at its training window.
            model.window_sizes = model._compute_window_sizes(replace(model.config, sequence_len=length))
            losses = []
            for document in documents:
                tokens = torch.tensor([document["tokens"][-(length + 1):]], dtype=torch.long, device=device)
                loss = model(tokens[:, :-1], tokens[:, 1:], loss_reduction="none")
                losses.append(loss.reshape(1, length)[:, -args.target_tokens:].mean().item())
            nll = statistics.mean(losses)
            row = dict(checkpoint=str(checkpoint), step=step, trained_length=trained_length,
                       context_length=length, extrapolated=length > trained_length,
                       documents=len(documents), scored_tokens=len(documents) * args.target_tokens,
                       nll=nll, perplexity=math.exp(nll), per_document_nll=losses)
            conditions.append(row)
            print(f"step={step} trained={trained_length} eval={length}: NLL={nll:.5f}, PPL={math.exp(nll):.3f}", flush=True)
        del model
    comparisons = []
    for length in args.lengths:
        before, after = [row for row in conditions if row["context_length"] == length]
        delta = [b - a for a, b in zip(before["per_document_nll"], after["per_document_nll"])]
        comparisons.append(dict(context_length=length, metric="checkpoint2_minus_checkpoint1_nll", **paired_stats(delta)))
    context_gains = []
    for checkpoint in args.checkpoint_dirs:
        rows = [row for row in conditions if row["checkpoint"] == str(checkpoint)]
        short = rows[0]
        for row in rows[1:]:
            delta = [a - b for a, b in zip(short["per_document_nll"], row["per_document_nll"])]
            context_gains.append(dict(checkpoint=str(checkpoint), context_length=row["context_length"],
                                      metric="short_context_minus_long_context_nll", **paired_stats(delta)))
    result = dict(task="held_out_document_suffix_prediction", seed=args.seed,
                  target_tokens=args.target_tokens, validation_shard=list_parquet_files()[-1],
                  documents=[{key: value for key, value in doc.items() if key != "tokens"} for doc in documents],
                  conditions=conditions, checkpoint_deltas=comparisons, context_gains=context_gains,
                  limitations="Checkpoint 2 has extra training tokens. Deltas alone do not establish a causal benefit of longer-context training; use a matched-token short-context control. Intervals use a normal approximation over documents, which may be correlated. Synthetic smoke data cannot measure quality.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    compute_cleanup()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--checkpoint-dirs", type=Path, nargs=2, required=True)
    cli.add_argument("--steps", type=int, nargs=2, required=True)
    cli.add_argument("--lengths", type=int, nargs="+", default=[512, 1024, 2048])
    cli.add_argument("--num-docs", type=int, default=32)
    cli.add_argument("--target-tokens", type=int, default=128)
    cli.add_argument("--seed", type=int, default=42)
    cli.add_argument("--device-type", choices=("cpu", "cuda", "mps"), default="cpu")
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    args.lengths = sorted(set(args.lengths))
    if args.num_docs < 1 or not 1 <= args.target_tokens < min(args.lengths):
        cli.error("require num-docs > 0 and 1 <= target-tokens < every length")
    evaluate(args)


if __name__ == "__main__":
    main()
