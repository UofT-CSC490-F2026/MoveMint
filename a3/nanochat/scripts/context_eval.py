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
import random
import statistics

import torch

from nanochat.checkpoint_manager import build_model
from nanochat.common import compute_init, compute_cleanup
from nanochat.dataset import list_parquet_files, parquets_iter_batched


def select_documents(tokenizer, max_length, count, seed, max_scanned=2000):
    # Reservoir sample eligible documents from a bounded held-out prefix, not the
    # shortest documents or a separate sample for each condition.
    rng = random.Random(seed)
    documents, eligible = [], 0
    seen = set()
    scanned = 0
    for batch in parquets_iter_batched("val"):
        for text in batch:
            scanned += 1
            text_hash = hashlib.sha256(text.encode()).hexdigest()
            tokens = tokenizer.encode(text, prepend=tokenizer.get_bos_token_id())
            if len(tokens) >= max_length + 1 and text_hash not in seen:
                seen.add(text_hash)
                eligible += 1
                record = dict(tokens=tokens[:max_length + 1],
                              text_sha256=text_hash, row=scanned - 1)
                if len(documents) < count:
                    documents.append(record)
                else:
                    index = rng.randrange(eligible)
                    if index < count:
                        documents[index] = record
            if scanned >= max_scanned:
                break
        if scanned >= max_scanned:
            break
    if len(documents) < count:
        raise ValueError(f"Found only {len(documents)} held-out documents with >= {max_length + 1} tokens; requested {count}. Reduce --num-docs or supply longer validation documents.")
    return documents


def paired_stats(values, seed=42, resamples=2000):
    """Resample documents, preserving pairing within each document's delta."""
    mean = statistics.mean(values)
    stderr = statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None
    interval = None
    if len(values) > 1:
        rng = random.Random(seed)
        means = sorted(statistics.mean(rng.choices(values, k=len(values))) for _ in range(resamples))
        interval = [means[int(0.025 * (resamples - 1))], means[math.ceil(0.975 * (resamples - 1))]]
    return dict(mean=mean, standard_error=stderr, documents=len(values),
                bootstrap_95pct_interval=interval)


def suffix_loss(model, tokens, target_tokens, device):
    tokens = torch.tensor([tokens], dtype=torch.long, device=device)
    loss = model(tokens[:, :-1], tokens[:, 1:], loss_reduction="none")
    value = loss.reshape(1, -1)[:, -target_tokens:].mean().item()
    if not math.isfinite(value):
        raise ValueError("Non-finite evaluation loss; inspect the checkpoint before comparing scores")
    return value


def swap_distant_prefix(tokens, unrelated_tokens, recent_length):
    """Keep the shortest condition's input and targets; replace only older text."""
    prefix_length = len(tokens) - (recent_length + 1)
    return unrelated_tokens[:prefix_length] + tokens[prefix_length:]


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
            documents = select_documents(tokenizer, max(args.lengths), args.num_docs, args.seed,
                                         max_scanned=getattr(args, "scan_docs", 2000))
        if max(args.lengths) > model.rotary_seq_len:
            model.rotary_seq_len = max(args.lengths)
            model.cos, model.sin = model._precompute_rotary_embeddings(model.rotary_seq_len, model.config.n_embd // model.config.n_head)
        for length in args.lengths:
            # Resize attention windows, never the trained weights or RoPE frequencies.
            # This avoids silently capping checkpoint 1 at its training window.
            model.window_sizes = model._compute_window_sizes(replace(model.config, sequence_len=length))
            losses = []
            control_losses = []
            for index, document in enumerate(documents):
                tokens = document["tokens"][-(length + 1):]
                losses.append(suffix_loss(model, tokens, args.target_tokens, device))
                if length > min(args.lengths) and len(documents) > 1:
                    unrelated = documents[(index + 1) % len(documents)]["tokens"][-(length + 1):]
                    control = swap_distant_prefix(tokens, unrelated, min(args.lengths))
                    control_losses.append(suffix_loss(model, control, args.target_tokens, device))
            nll = statistics.mean(losses)
            row = dict(checkpoint=str(checkpoint), step=step, trained_length=trained_length,
                       context_length=length, extrapolated=length > trained_length,
                       documents=len(documents), scored_tokens=len(documents) * args.target_tokens,
                       nll=nll, perplexity=math.exp(nll), per_document_nll=losses,
                       nll_uncertainty=paired_stats(losses, args.seed))
            if control_losses:
                sensitivity = [control - original for original, control in zip(losses, control_losses)]
                row["distant_context_control"] = dict(
                    intervention="replace_distant_prefix_with_next_sampled_document",
                    preserved_recent_length=min(args.lengths),
                    nll=statistics.mean(control_losses), per_document_nll=control_losses,
                    metric="unrelated_prefix_minus_original_nll",
                    fraction_documents_hurt_by_swap=sum(value > 0 for value in sensitivity) / len(sensitivity),
                    **paired_stats(sensitivity, args.seed))
            conditions.append(row)
            print(f"step={step} trained={trained_length} eval={length}: NLL={nll:.5f}, PPL={math.exp(nll):.3f}", flush=True)
        del model
    comparisons = []
    for length in args.lengths:
        before, after = [row for row in conditions if row["context_length"] == length]
        delta = [b - a for a, b in zip(before["per_document_nll"], after["per_document_nll"])]
        regressions = sorted((dict(document_index=index, text_sha256=documents[index]["text_sha256"],
                                   nll_increase=value) for index, value in enumerate(delta) if value > 0),
                             key=lambda item: item["nll_increase"], reverse=True)[:5]
        comparisons.append(dict(context_length=length, metric="checkpoint2_minus_checkpoint1_nll",
                                fraction_documents_improved=sum(value < 0 for value in delta) / len(delta),
                                largest_regressions=regressions, **paired_stats(delta, args.seed)))
    context_gains = []
    for checkpoint in args.checkpoint_dirs:
        rows = [row for row in conditions if row["checkpoint"] == str(checkpoint)]
        short = rows[0]
        for row in rows[1:]:
            delta = [a - b for a, b in zip(short["per_document_nll"], row["per_document_nll"])]
            context_gains.append(dict(checkpoint=str(checkpoint), context_length=row["context_length"],
                                      metric="short_context_minus_long_context_nll", **paired_stats(delta, args.seed)))
    result = dict(task="held_out_document_suffix_prediction", seed=args.seed,
                  target_tokens=args.target_tokens, validation_shard=list_parquet_files()[-1],
                  documents=[{key: value for key, value in doc.items() if key != "tokens"} for doc in documents],
                  conditions=conditions, checkpoint_deltas=comparisons, context_gains=context_gains,
                  protocol=dict(primary_metric="paired checkpoint NLL difference at each input length; lower is better",
                                task="predict the same held-out document suffix with different amounts of preceding context",
                                sampling=f"seeded reservoir over unique eligible documents in the first {getattr(args, 'scan_docs', 2000)} validation rows",
                                uncertainty="2000 document bootstrap resamples, percentile 95% intervals; paired deltas resampled as units",
                                distant_context_control="positive loss increase after prefix replacement suggests useful distant context; skipped with one document",
                                lecture_reference="Lecture 7, slides 24 (task-relevant metrics), 29 (error bars), 32 (failure scenarios and metric granularity)"),
                  limitations="Checkpoint 2 has extra training tokens. Deltas alone do not establish a causal benefit of longer-context training; use a matched-token short-context control. Bootstrap intervals assume independent documents and do not cover training-seed variation; duplicated or correlated sources can overstate precision. Prefix swaps introduce unnatural text and test context sensitivity, not factual retrieval or reasoning. The bounded sample excludes short documents and may not represent deployment data. Synthetic smoke data cannot measure quality.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    compute_cleanup()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--checkpoint-dirs", type=Path, nargs=2, required=True)
    cli.add_argument("--steps", type=int, nargs=2, required=True)
    cli.add_argument("--lengths", type=int, nargs="+", default=[512, 1024, 2048])
    cli.add_argument("--num-docs", type=int, default=32)
    cli.add_argument("--scan-docs", type=int, default=2000)
    cli.add_argument("--target-tokens", type=int, default=128)
    cli.add_argument("--seed", type=int, default=42)
    cli.add_argument("--device-type", choices=("cpu", "cuda", "mps"), default="cpu")
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    args.lengths = sorted(set(args.lengths))
    if args.num_docs < 1 or args.scan_docs < args.num_docs or not 1 <= args.target_tokens < min(args.lengths):
        cli.error("require scan-docs >= num-docs > 0 and 1 <= target-tokens < every length")
    evaluate(args)


if __name__ == "__main__":
    main()
