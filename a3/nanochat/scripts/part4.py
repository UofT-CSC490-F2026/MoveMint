"""Two-stage short-to-long pretraining and matched held-out continuation evaluation."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def parse_args():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--short-length", type=int, default=512)
    cli.add_argument("--long-length", type=int, default=2048)
    cli.add_argument("--short-steps", type=int, default=100)
    cli.add_argument("--long-steps", type=int, default=25, help="additional optimizer steps after checkpoint 1")
    cli.add_argument("--depth", type=int, default=4)
    cli.add_argument("--aspect-ratio", type=int, default=64)
    cli.add_argument("--head-dim", type=int, default=64)
    cli.add_argument("--window-pattern", default="L", help="attention windows; Part 4 defaults to full attention")
    cli.add_argument("--rope-pattern", default="R")
    cli.add_argument("--peri-ln", action="store_true")
    cli.add_argument("--no-qk-norm", action="store_true")
    cli.add_argument("--seed", type=int, default=42, help="weight initialization seed")
    cli.add_argument("--device-type", choices=("cpu", "cuda", "mps"), default="cpu")
    cli.add_argument("--device-batch-size", type=int, default=1)
    cli.add_argument("--total-batch-size", type=int, default=2048, help="tokens per optimizer step, held constant across stages")
    cli.add_argument("--eval-docs", type=int, default=32)
    cli.add_argument("--eval-scan-docs", type=int, default=2000, help="validation rows to scan for eligible evaluation documents")
    cli.add_argument("--target-tokens", type=int, default=128)
    cli.add_argument("--prepare-data", action="store_true", help="download a small corpus subset and train a tokenizer if missing")
    cli.add_argument("--preflight-only", action="store_true", help="validate data, tokenizer, model and evaluation sample without training")
    cli.add_argument("--save-every", type=int, default=1000, help="save intermediate checkpoints every N training steps")
    cli.add_argument("--train-shards", type=int, default=2)
    cli.add_argument("--tokenizer-chars", type=int, default=10_000_000)
    cli.add_argument("--vocab-size", type=int, default=4096)
    cli.add_argument("--compile", action="store_true", help="enable torch.compile (off by default for local portability)")
    cli.add_argument("--smoke-test", action="store_true", help="synthetic data, tiny model, one step per stage; keeps 512/2048 lengths")
    args = cli.parse_args()
    if args.smoke_test:
        args.short_length, args.long_length = 512, 2048
        args.short_steps = args.long_steps = 1
        args.depth, args.aspect_ratio, args.head_dim = 1, 32, 32
        args.device_batch_size, args.total_batch_size = 1, 2048
        args.eval_docs, args.target_tokens = 2, 32
        args.vocab_size, args.tokenizer_chars = 512, 80_000
    positive = ("short_steps", "long_steps", "depth", "aspect_ratio", "head_dim", "device_batch_size",
                "total_batch_size", "eval_docs", "eval_scan_docs", "target_tokens", "train_shards", "tokenizer_chars", "vocab_size", "save_every")
    for name in positive:
        if getattr(args, name) <= 0:
            cli.error(f"--{name.replace('_', '-')} must be positive")
    if not 2 <= args.short_length < args.long_length:
        cli.error("require 2 <= short-length < long-length")
    if args.head_dim % 2 or args.depth * args.aspect_ratio < 24:
        cli.error("head-dim must be even and model width must be at least 24")
    if not args.target_tokens < args.short_length:
        cli.error("target-tokens must be smaller than short-length")
    for length in (args.short_length, args.long_length):
        if args.total_batch_size % (args.device_batch_size * length):
            cli.error("total-batch-size must be divisible by device-batch-size * each context length")
    return args


def run(module, *arguments):
    command = [sys.executable, "-m", module, *map(str, arguments)]
    print("Launching:", " ".join(command), flush=True)
    subprocess.run(command, check=True)


def prepare(args, cache):
    if args.smoke_test:
        import pyarrow as pa
        import pyarrow.parquet as pq
        data = cache / "base_data_climbmix"
        data.mkdir(parents=True, exist_ok=False)
        # Distinct train/val text. This fixture only verifies execution, not model quality.
        for name, word in (("00000", "training"), ("99999", "validation")):
            text = (f"This is the {word} document about rivers, forests, cities and books. " * 500)
            pq.write_table(pa.table({"text": [text + str(i) for i in range(128)]}),
                           data / f"shard_{name}.parquet", row_group_size=32)
    elif args.prepare_data:
        run("nanochat.dataset", "-n", args.train_shards, "-w", 2)
        from nanochat.dataset import MAX_SHARD, index_to_filename
        required = [*range(min(args.train_shards, MAX_SHARD)), MAX_SHARD]
        missing = [index_to_filename(index) for index in required
                   if not (cache / "base_data_climbmix" / index_to_filename(index)).is_file()]
        if missing:
            raise RuntimeError(f"Dataset preparation did not download required shards: {missing}")
    if (args.prepare_data or args.smoke_test) and not (cache / "tokenizer" / "tokenizer.pkl").exists():
        run("scripts.tok_train", "--max-chars", args.tokenizer_chars, "--vocab-size", args.vocab_size)
    from nanochat.dataset import list_parquet_files
    shards = list_parquet_files()
    if len(shards) < 2 or not (cache / "tokenizer" / "tokenizer.pkl").exists() or not (cache / "tokenizer" / "token_bytes.pt").exists():
        raise RuntimeError("Need at least one train shard, one held-out shard, and a trained tokenizer. Pass --prepare-data on first use.")


def preflight(args, cache, output):
    from dataclasses import asdict
    import hashlib
    import pyarrow.parquet as pq
    import torch
    from nanochat.dataset import list_parquet_files
    from nanochat.gpt import GPT, GPTConfig
    from nanochat.tokenizer import get_tokenizer, get_token_bytes
    from scripts.context_eval import select_documents

    tokenizer = get_tokenizer()
    vocab_size = tokenizer.get_vocab_size()
    if not args.smoke_test and vocab_size != args.vocab_size:
        raise ValueError(f"Cached tokenizer has {vocab_size} entries; requested {args.vocab_size}. Use a separate cache or the matching vocabulary setting.")
    if len(get_token_bytes(device="cpu")) != vocab_size:
        raise ValueError("Tokenizer and token-byte table sizes differ")
    files = list_parquet_files()
    shards = []
    for path in files:
        parquet = pq.ParquetFile(path)
        if "text" not in parquet.schema.names or parquet.metadata.num_rows == 0:
            raise ValueError(f"Missing text data in {path}")
        shards.append(dict(path=str(path), rows=parquet.metadata.num_rows, bytes=Path(path).stat().st_size))
    width = ((args.depth * args.aspect_ratio + args.head_dim - 1) // args.head_dim) * args.head_dim
    config = GPTConfig(sequence_len=args.long_length, vocab_size=vocab_size, n_layer=args.depth,
                       n_head=width // args.head_dim, n_kv_head=width // args.head_dim,
                       n_embd=width, window_pattern=args.window_pattern,
                       peri_ln=args.peri_ln, rope_pattern=args.rope_pattern, qk_norm=not args.no_qk_norm)
    with torch.device("meta"):
        model = GPT(config)
    documents = select_documents(tokenizer, args.long_length, args.eval_docs, seed=42, max_scanned=args.eval_scan_docs)
    if args.device_type == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested but no GPU is available")
    result = dict(status="passed", model_config=asdict(config), parameter_counts=model.num_scaling_params(),
                  tokenizer_sha256=hashlib.sha256((cache / "tokenizer/tokenizer.pkl").read_bytes()).hexdigest(),
                  shards=shards, validation_shard=files[-1], eval_documents=len(documents), eval_scan_docs=args.eval_scan_docs,
                  eval_sample=[{key: value for key, value in doc.items() if key != "tokens"} for doc in documents],
                  short_tokens=args.short_steps * args.total_batch_size,
                  continuation_tokens=args.long_steps * args.total_batch_size,
                  gpu=torch.cuda.get_device_name(0) if args.device_type == "cuda" else None)
    (output / "preflight.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Preflight passed: {result['parameter_counts']['total']:,} parameters; {len(documents)} eligible validation documents; {len(shards) - 1} train shards", flush=True)
    return result


def main():
    args = parse_args()
    output = Path(os.environ["NANOCHAT_RUN_DIR"])
    cache = Path(os.environ["NANOCHAT_BASE_DIR"])
    if args.smoke_test:
        cache = output / "smoke-cache"
        cache.mkdir()
        os.environ["NANOCHAT_BASE_DIR"] = str(cache)
    os.environ.setdefault("OMP_NUM_THREADS", "4")
    if not args.compile:
        # Upstream optimizer helpers also use torch.compile decorators.
        os.environ["TORCH_COMPILE_DISABLE"] = "1"
    prepare(args, cache)
    preflight(args, cache, output)
    if args.preflight_only:
        return
    total_steps = args.short_steps + args.long_steps
    tag = output.name
    short_tag, long_tag = f"{tag}_short", f"{tag}_long"
    checkpoint_root = cache / "base_checkpoints"
    short_dir, long_dir = checkpoint_root / short_tag, checkpoint_root / long_tag
    common = ["--depth", args.depth, "--aspect-ratio", args.aspect_ratio,
              "--head-dim", args.head_dim, "--window-pattern", args.window_pattern,
              "--rope-pattern", args.rope_pattern, "--seed", args.seed,
              "--device-type", args.device_type, "--device-batch-size", args.device_batch_size,
              "--total-batch-size", args.total_batch_size, "--schedule-iterations", total_steps,
              "--warmup-steps", min(10, max(1, args.short_steps // 10)),
              "--save-every", args.save_every,
              "--eval-every", -1, "--core-metric-every", -1, "--sample-every", -1]
    if not args.compile:
        common.append("--disable-compile")
    if args.peri_ln:
        common.append("--peri-ln")
    if args.no_qk_norm:
        common.append("--no-qk-norm")
    config = dict(vars(args), total_steps=total_steps,
                  short_tokens=args.short_steps * args.total_batch_size,
                  long_tokens=args.long_steps * args.total_batch_size,
                  short_checkpoint=str(short_dir), long_checkpoint=str(long_dir))
    (output / "part4_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    run("scripts.base_train", *common, "--max-seq-len", args.short_length,
        "--num-iterations", args.short_steps, "--model-tag", short_tag)
    run("scripts.base_train", *common, "--max-seq-len", args.long_length,
        "--num-iterations", total_steps, "--model-tag", long_tag,
        "--resume-from-step", args.short_steps, "--resume-checkpoint-dir", short_dir)
    lengths = sorted({args.short_length, (args.short_length + args.long_length) // 2, args.long_length})
    # Include the conventional midpoint when using the assignment's default lengths.
    if (args.short_length, args.long_length) == (512, 2048):
        lengths = [512, 1024, 2048]
    run("scripts.context_eval", "--checkpoint-dirs", short_dir, long_dir,
        "--steps", args.short_steps, total_steps, "--lengths", *lengths,
        "--num-docs", args.eval_docs, "--target-tokens", args.target_tokens,
        "--scan-docs", args.eval_scan_docs,
        "--device-type", args.device_type, "--output", output / "context_eval.json")


if __name__ == "__main__":
    main()
