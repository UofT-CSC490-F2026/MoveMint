"""Fetch small pilot artifacts and compare paired held-out validation scores."""
import argparse
import json
from pathlib import Path

VARIANTS = ("conservative", "ema", "successes", "ema-successes")


def fetch(prefix, destination):
    import modal
    volume = modal.Volume.from_name("nanochat-vol")
    for variant in VARIANTS:
        tag = prefix + "-" + variant
        local = destination / tag
        local.mkdir(parents=True, exist_ok=True)
        for name in ("config.json", "status.json", "result.json", "wandb.json", "metrics.jsonl"):
            try:
                data = b"".join(volume.read_file(f"nanochat_cache/a4/{tag}/{name}"))
            except (modal.exception.NotFoundError, FileNotFoundError):
                continue
            (local / name).write_bytes(data)


def summarize(prefix, destination):
    rows = []
    indices = None
    for variant in VARIANTS:
        root = destination / (prefix + "-" + variant)
        if not (root / "config.json").exists():
            rows.append({"variant": variant, "status": "pending", "scores": {}})
            continue
        config = json.loads((root / "config.json").read_text(encoding="utf-8"))
        if config["rl_weight"] != 0 or config["eval_split"] != "train-holdout":
            raise ValueError("Pilot purity/validation contract violated")
        if indices is not None and indices != config["evaluation_indices"]:
            raise ValueError("Pilot validation questions do not match")
        indices = config["evaluation_indices"]
        metrics = []
        if (root / "metrics.jsonl").exists():
            for line in (root / "metrics.jsonl").read_text(encoding="utf-8").splitlines():
                try:
                    metrics.append(json.loads(line))
                except json.JSONDecodeError:
                    pass  # an in-progress volume snapshot may end mid-append
        scores = {row["step"]: row["eval/greedy_accuracy"] for row in metrics if "eval/greedy_accuracy" in row}
        status = json.loads((root / "status.json").read_text())["status"] if (root / "status.json").exists() else "unknown"
        result = json.loads((root / "result.json").read_text()) if (root / "result.json").exists() else {}
        if result.get("early_stopped"):
            status = "early stopped"
        wandb = json.loads((root / "wandb.json").read_text()) if (root / "wandb.json").exists() else {}
        training = [row for row in metrics if "train/correctness" in row]
        rows.append({"variant": variant, "status": status, "scores": scores,
                     "validation_questions": len(config["evaluation_indices"]), "rl_weight": config["rl_weight"],
                     "latest_step": training[-1]["step"] if training else 0,
                     "generated_tokens": training[-1]["train/generated_tokens"] if training else 0,
                     "result": result, "wandb_url": wandb.get("url")})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", default="a4-d20-sdpo-pilot-v1")
    parser.add_argument("--output", type=Path, default=Path("a4/outputs/sdpo-pilots"))
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.fetch:
        fetch(args.prefix, args.output)
    rows = summarize(args.prefix, args.output)
    lines = ["| Pilot | State | Latest step | Initial | Step 5 | Step 10 | Step 15 |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for row in rows:
        scores = [f"{row['scores'][step]:.2%}" if step in row["scores"] else "—" for step in (0, 5, 10, 15)]
        lines.append("| " + " | ".join([row["variant"], row["status"], str(row.get("latest_step", 0)), *scores]) + " |")
    text = "\n".join(lines) + "\n"
    (args.output / "summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    (args.output / "summary.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
