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
    cli.add_argument("--device-type", choices=("cpu", "cuda", "mps"), default="cpu")
    cli.add_argument("--device-batch-size", type=int, default=1)
    cli.add_argument("--total-batch-size", type=int, default=2048, help="tokens per optimizer step, held constant across stages")
    cli.add_argument("--eval-docs", type=int, default=32)
    cli.add_argument("--target-tokens", type=int, default=128)
    cli.add_argument("--prepare-data", action="store_true", help="download a small corpus subset and train a tokenizer if missing")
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
                "total_batch_size", "eval_docs", "target_tokens", "train_shards", "tokenizer_chars", "vocab_size")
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
    if (args.prepare_data or args.smoke_test) and not (cache / "tokenizer" / "tokenizer.pkl").exists():
        run("scripts.tok_train", "--max-chars", args.tokenizer_chars, "--vocab-size", args.vocab_size)
    from nanochat.dataset import list_parquet_files
    shards = list_parquet_files()
    if len(shards) < 2 or not (cache / "tokenizer" / "tokenizer.pkl").exists() or not (cache / "tokenizer" / "token_bytes.pt").exists():
        raise RuntimeError("Need at least one train shard, one held-out shard, and a trained tokenizer. Pass --prepare-data on first use.")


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
    total_steps = args.short_steps + args.long_steps
    tag = output.name
    short_tag, long_tag = f"{tag}_short", f"{tag}_long"
    checkpoint_root = cache / "base_checkpoints"
    short_dir, long_dir = checkpoint_root / short_tag, checkpoint_root / long_tag
    common = ["--depth", args.depth, "--aspect-ratio", args.aspect_ratio,
              "--head-dim", args.head_dim, "--window-pattern", "L",
              "--device-type", args.device_type, "--device-batch-size", args.device_batch_size,
              "--total-batch-size", args.total_batch_size, "--schedule-iterations", total_steps,
              "--warmup-steps", min(10, max(1, args.short_steps // 10)),
              "--eval-every", -1, "--core-metric-every", -1, "--sample-every", -1]
    if not args.compile:
        common.append("--disable-compile")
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
        "--device-type", args.device_type, "--output", output / "context_eval.json")


if __name__ == "__main__":
    main()
