"""Compute and independently verify gold measurements for the four new exercises."""

from collections import Counter
from datetime import datetime, timezone
import os

import pyarrow.parquet as pq

from data_pipeline.exercise_gold import EXERCISE_KINDS, build_gold
from . import gold_worker
from .workflow_worker import (
    check_identity, check_outputs, download_pinned, get_json, object_info,
    output_tables, put_json, split_uri, upload,
)


def load_manifest(s3, request, raw_bucket, cleaned_bucket):
    manifest = gold_worker.load_manifest(s3, request, raw_bucket, cleaned_bucket, dataset="exercise_gold")
    return manifest


def build(root, manifest, generated_at):
    paths = build_gold(root / "silver", root / "exercise_gold", run_id=manifest["run_id"], seed=manifest["split_seed"],
                       n_test=manifest["n_test_participants"], created_at=generated_at,
                       previous_split=root / "previous" / "participant_splits.parquet" if manifest["previous_gold"] else None)
    return paths


def process(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    folder, names = output_tables("exercise_gold")
    generated_at = datetime.now(timezone.utc)
    with gold_worker.staged_inputs(s3, manifest, bucket) as root:
        paths = build(root, manifest, generated_at)
        for name in names:
            upload(s3, bucket, f"{prefix}/{folder}/{name}.parquet", paths[name])
    outputs = {name: object_info(s3, f"{output}/{folder}/{name}.parquet") for name in names}
    receipt = {"request": request, "attempt_id": attempt_id, "outputs": outputs,
               "image": os.environ.get("WORKFLOW_IMAGE", "local"), "inputs": gold_worker.receipt_inputs(manifest),
               "generated_at": generated_at.isoformat()}
    put_json(s3, bucket, prefix + "/processed.json", receipt)


def verify(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    receipt, _ = get_json(s3, bucket, prefix + "/processed.json")
    check_identity(receipt, request, attempt_id)
    check_outputs(receipt, request, output)
    if receipt.get("inputs") != gold_worker.receipt_inputs(manifest):
        raise ValueError("Gold receipt inputs differ from the pinned request")
    with gold_worker.staged_inputs(s3, manifest, bucket) as root:
        expected = build(root, manifest, datetime.fromisoformat(receipt["generated_at"]))
        tables = {}
        for name, entry in receipt["outputs"].items():
            if object_info(s3, entry["uri"]) != entry:
                raise ValueError("Gold output changed before verification")
            path = download_pinned(s3, *split_uri(entry["uri"]), entry, root / "accepted" / f"{name}.parquet")
            tables[name] = pq.read_table(path)
            if not tables[name].equals(pq.read_table(expected[name]), check_metadata=True):
                raise ValueError(f"{name} differs from independently recomputed gold")
        features = tables["movement_features"].to_pylist()
        trials = tables["balance_trials"].to_pylist()
        expected_windows = set()
        for folder in (root / "silver").iterdir():
            recordings = pq.read_table(folder / "recordings.parquet").to_pylist()
            for r in recordings:
                if EXERCISE_KINDS[r["exercise_id"]] == "trial":
                    expected_windows.add((r["recording_id"], None))
            expected_windows.update((r["recording_id"], r["rep_index"]) for r in
                                    pq.read_table(folder / "rep_annotations.parquet").to_pylist())
        windows = ({(r["recording_id"], r["rep_index"]) for r in features}
                   | {(r["recording_id"], None) for r in trials})
        if windows != expected_windows or any(EXERCISE_KINDS[r["exercise_id"]] != "rep" for r in features):
            raise ValueError("Gold does not cover every source trial and supplied rep, one table each")
        summary = {"rows": {name: t.num_rows for name, t in tables.items()},
                   "exercise_windows": dict(Counter(r["exercise_id"] for r in features + trials)),
                   "usable_windows": dict(Counter(r["exercise_id"] for r in features + trials if r["is_usable"])),
                   "labelled_windows": sum(r["label_correct"] is not None for r in features)}
    put_json(s3, bucket, prefix + "/verified.json", {**receipt, "verified": True, "summary": summary,
                                                   "verified_at": datetime.now(timezone.utc).isoformat()})
