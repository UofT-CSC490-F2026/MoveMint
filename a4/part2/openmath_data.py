"""OpenMathInstruct-2 -> GSM8K-style answers and nanochat conversations.

Formatting helpers use only the standard library. Preparation runs on Modal CPU.
"""
import hashlib
import json
from pathlib import Path
import re
import unicodedata

DATASET = "nvidia/OpenMathInstruct-2"


def file_sha256(path):
    """Works with Python 3.10 in the frozen training image."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def format_example(row):
    """Keep the supplied rationale and append the dataset's authoritative answer."""
    fields = {}
    for name in ("problem", "generated_solution", "expected_answer"):
        value = row.get(name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing or empty {name}")
        fields[name] = value.strip()
    answer = fields["expected_answer"]
    if "####" in answer or "\n" in answer or "\r" in answer:
        raise ValueError("Final answer must fit on one line and contain no delimiter")
    # Remove an existing terminal GSM8K answer rather than duplicating it.
    explanation = re.sub(r"\s*####[^\n]*\s*$", "", fields["generated_solution"]).strip()
    if not explanation or "####" in explanation:
        raise ValueError("Ambiguous answer delimiter in explanation")
    return {"problem": fields["problem"], "answer": f"{explanation}\n#### {answer}",
            "problem_source": row.get("problem_source", "unknown")}


def conversation(row):
    return {"messages": [{"role": "user", "content": row["problem"]},
                         {"role": "assistant", "content": row["answer"]}]}


def split_for_problem(problem, seed=42):
    """Group repeated problems into the same split; reserve approximately 1%."""
    normalized = " ".join(unicodedata.normalize("NFKC", problem).split()).casefold()
    digest = hashlib.sha256(f"{seed}:{normalized}".encode()).digest()
    return "val" if int.from_bytes(digest[:8], "big") % 100 == 0 else "train"


def prepare_dataset(destination, tokenizer, split="train_1M", max_tokens=2048):
    """Pin the Hub revision, stream parquet batches, and write filtered parquet."""
    import collections
    import os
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
    schema = pa.schema([("problem", pa.string()), ("answer", pa.string()),
                        ("problem_source", pa.string())])
    counts = collections.Counter()
    sources = collections.Counter()
    total_tokens = collections.Counter()
    writers = {part: pq.ParquetWriter(destination / f"{part}.parquet.tmp", schema,
                                     compression="zstd") for part in ("train", "val")}
    try:
        for filename in filenames:
            local = destination / Path(filename).name
            if not local.exists():
                print(f"Downloading {filename} at {revision}", flush=True)
                with request(f"https://huggingface.co/datasets/{DATASET}/resolve/{revision}/{filename}") as response:
                    with local.with_suffix(".download").open("wb") as output:
                        import shutil
                        shutil.copyfileobj(response, output)
                local.with_suffix(".download").replace(local)
            for batch in pq.ParquetFile(local).iter_batches(batch_size=2048):
                pending = {"train": [], "val": []}
                for raw in batch.to_pylist():
                    counts["seen"] += 1
                    try:
                        row = format_example(raw)
                    except ValueError:
                        counts["invalid"] += 1
                        continue
                    # Disable renderer truncation to measure the complete answer, including EOS.
                    ids, mask = tokenizer.render_conversation(conversation(row), max_tokens=1_000_000)
                    if len(ids) > max_tokens:
                        counts["over_context"] += 1
                        continue
                    if not any(mask):
                        raise ValueError("Example has no supervised tokens")
                    part = split_for_problem(row["problem"])
                    pending[part].append(row)
                    counts[part] += 1
                    total_tokens[part] += len(ids)
                    sources[row["problem_source"]] += 1
                for part, rows in pending.items():
                    if rows:
                        writers[part].write_table(pa.Table.from_pylist(rows, schema=schema))
                if counts["seen"] % 100352 < 2048:
                    print(json.dumps(dict(counts)), flush=True)
    finally:
        for writer in writers.values():
            writer.close()
    if not counts["train"] or not counts["val"]:
        raise ValueError("Both splits must be nonempty")
    hashes = {}
    for part in writers:
        path = destination / f"{part}.parquet"
        path.with_suffix(".parquet.tmp").replace(path)
        hashes[part] = file_sha256(path)
    manifest = {"dataset": DATASET, "revision": revision, "split": split,
                "max_tokens": max_tokens, "seed": 42, "counts": dict(counts),
                "tokens": dict(total_tokens), "sources": dict(sources), "sha256": hashes,
                "format": "generated_solution + newline + #### + expected_answer",
                "validation": "sha256(seed:normalized_problem) modulo 100 == 0"}
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return manifest


class OpenMathTask:
    """Arrow-backed conversations with a deterministic train permutation."""
    def __init__(self, directory, split):
        import numpy as np
        import pyarrow.parquet as pq
        self.table = pq.read_table(Path(directory) / f"{split}.parquet", memory_map=True)
        self.order = np.random.default_rng(42).permutation(len(self.table)) if split == "train" else None

    def __len__(self):
        return len(self.table)

    def __getitem__(self, index):
        index = int(self.order[index]) if self.order is not None else index
        return conversation({name: self.table[name][index].as_py() for name in ("problem", "answer")})


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--split", choices=["train", "train_1M", "train_2M", "train_5M"], default="train_1M")
    args = parser.parse_args()
    from nanochat.tokenizer import get_tokenizer
    print(json.dumps(prepare_dataset(args.output, get_tokenizer(), args.split), indent=2))
