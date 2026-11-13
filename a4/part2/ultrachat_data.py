"""UltraChat 200K -> nanochat conversations that fit the context whole.

Same pattern as openmath_data.py: prepare_dataset() runs once on Modal CPU,
pins the Hub revision, and writes a filtered parquet; UltraChatTask reads it.

render_conversation() truncates at 2048 tokens, which would cut an assistant
reply mid-sentence and drop <|assistant_end|>. So conversations longer than
max_tokens are SKIPPED, never truncated. Rows nanochat cannot render (turns not
alternating user/assistant, empty turns, ending on a user turn) are skipped too.
Formatting helpers use only the standard library.
"""
import hashlib
import json
from pathlib import Path

DATASET = "HuggingFaceH4/ultrachat_200k"


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def clean_messages(messages):
    """Return [{role, content}, ...] if nanochat can render it, else raise ValueError(reason)."""
    if not isinstance(messages, list) or len(messages) < 2:
        raise ValueError("too_few_turns")
    cleaned = []
    for i, message in enumerate(messages):
        role = message.get("role") if isinstance(message, dict) else None
        if role != ("user" if i % 2 == 0 else "assistant"):
            raise ValueError("bad_role_order")
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty_content")
        cleaned.append({"role": role, "content": content})
    if cleaned[-1]["role"] != "assistant":
        raise ValueError("ends_with_user")
    return cleaned


def prepare_dataset(destination, tokenizer, split="train_sft", max_tokens=2048):
    """Pin the Hub revision, stream parquet batches, and write the filtered parquet."""
    import collections
    import os
    import shutil
    import urllib.request
    import pyarrow as pa
    import pyarrow.parquet as pq

    destination = Path(destination)
    manifest_path = destination / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        if manifest["split"] != split or manifest["max_tokens"] != max_tokens:
            raise ValueError("Existing data has different settings")
        return manifest
    destination.mkdir(parents=True, exist_ok=True)
    headers = {}
    if os.environ.get("HF_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["HF_TOKEN"]

    def request(url):
        return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=180)

    with request(f"https://huggingface.co/api/datasets/{DATASET}") as response:
        info = json.load(response)
    revision = info["sha"]
    filenames = sorted(item["rfilename"] for item in info["siblings"]
                       if item["rfilename"].startswith(f"data/{split}-")
                       and item["rfilename"].endswith(".parquet"))
    if not filenames:
        raise ValueError(f"No parquet files for {split}")
    schema = pa.schema([("messages", pa.string()), ("tokens", pa.int32())])
    counts = collections.Counter()
    kept_lengths = []
    writer = pq.ParquetWriter(destination / "train.parquet.tmp", schema, compression="zstd")
    try:
        for filename in filenames:
            local = destination / Path(filename).name
            if not local.exists():
                print(f"Downloading {filename} at {revision}", flush=True)
                with request(f"https://huggingface.co/datasets/{DATASET}/resolve/{revision}/{filename}") as response:
                    with local.with_suffix(".download").open("wb") as output:
                        shutil.copyfileobj(response, output)
                local.with_suffix(".download").replace(local)
            for batch in pq.ParquetFile(local).iter_batches(batch_size=2048, columns=["messages"]):
                rows = []
                for raw in batch.column("messages").to_pylist():
                    counts["seen"] += 1
                    try:
                        messages = clean_messages(raw)
                    except ValueError as reason:
                        counts[f"invalid_{reason}"] += 1
                        continue
                    # Disable renderer truncation to measure the complete conversation.
                    ids, mask = tokenizer.render_conversation({"messages": messages}, max_tokens=1_000_000)
                    if len(ids) > max_tokens:
                        counts["over_context"] += 1
                        continue
                    if not any(mask):
                        raise ValueError("Example has no supervised tokens")
                    rows.append({"messages": json.dumps(messages, ensure_ascii=False), "tokens": len(ids)})
                    kept_lengths.append(len(ids))
                    counts["train"] += 1
                if rows:
                    writer.write_table(pa.Table.from_pylist(rows, schema=schema))
                if counts["seen"] % 20480 < 2048:
                    print(json.dumps(dict(counts)), flush=True)
    finally:
        writer.close()
    if not counts["train"]:
        raise ValueError("No UltraChat conversations fit the context")
    path = destination / "train.parquet"
    path.with_suffix(".parquet.tmp").replace(path)
    kept_lengths.sort()
    manifest = {"dataset": DATASET, "revision": revision, "split": split,
                "max_tokens": max_tokens, "seed": 42, "counts": dict(counts),
                "kept_fraction": counts["train"] / counts["seen"],
                "tokens": sum(kept_lengths), "median_tokens": kept_lengths[len(kept_lengths) // 2],
                "sha256": {"train": file_sha256(path)},
                "filter": f"rendered conversation <= {max_tokens} tokens; longer ones skipped, not truncated"}
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return manifest


class UltraChatTask:
    """Arrow-backed conversations with a deterministic permutation."""
    def __init__(self, directory):
        import numpy as np
        import pyarrow.parquet as pq
        self.table = pq.read_table(Path(directory) / "train.parquet", columns=["messages"], memory_map=True)
        self.order = np.random.default_rng(42).permutation(len(self.table))

    def __len__(self):
        return len(self.table)

    def __getitem__(self, index):
        return {"messages": json.loads(self.table["messages"][int(self.order[index])].as_py())}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    from nanochat.tokenizer import get_tokenizer
    print(json.dumps(prepare_dataset(args.output, get_tokenizer()), indent=2))
