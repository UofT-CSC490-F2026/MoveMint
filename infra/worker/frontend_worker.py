"""Frontend sessions on Fargate: landed session JSON -> silver -> inference-ready session gold.

The request pins every landed session file and, unless it asks for fresh baselines, a previous
accepted frontend run whose complete per-person baselines carry forward. Sessions are unlabeled.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile

import pyarrow.fs as fs
import pyarrow.parquet as pq

from data_pipeline.adapters.frontend import validate_payload
from data_pipeline.frontend import run_gold, run_silver
from data_pipeline.shared.features import N_CALIBRATION_REPS
from data_pipeline.shared.gold_schema import BASELINE_VERSION
from .workflow_worker import (
    check_identity, check_outputs, check_reference, download_pinned, get_json, load_request_manifest,
    object_info, output_tables, output_uri, put_json, read_success, split_uri, staged_sources, upload,
)


def load_manifest(s3, request, raw_bucket, cleaned_bucket):
    if request["dataset"] != "frontend":
        raise ValueError("Expected a frontend request")
    manifest = load_request_manifest(s3, request, raw_bucket)
    if "previous_frontend" not in manifest:
        raise ValueError("previous_frontend must be a pinned frontend run or explicitly null (fresh baselines)")
    if manifest["previous_frontend"] is not None:
        check_reference(manifest["previous_frontend"], cleaned_bucket)
    return manifest


def landed_files(root):
    """Every staged file must be <participant_id>/<session_id>.json holding a valid payload with those IDs."""
    paths = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    for relative in paths:
        payload = json.loads((root / relative).read_text(encoding="utf-8"))
        validate_payload(payload)
        if PurePosixPath(relative).parts != (payload["participant_id"], f"{payload['session_id']}.json"):
            raise ValueError(f"{relative}: expected {payload['participant_id']}/{payload['session_id']}.json")
    return paths


@contextmanager
def staged_inputs(s3, manifest, cleaned_bucket):
    """Work directory with landing/<participant>/<session>.json and, if pinned, previous/rep_baselines.parquet."""
    with staged_sources(s3, manifest, landed_files) as root, \
            tempfile.TemporaryDirectory(prefix="movemint-frontend-") as directory:
        work = Path(directory)
        shutil.copytree(root, work / "landing")
        if manifest["previous_frontend"] is not None:
            record = read_success(s3, manifest["previous_frontend"], cleaned_bucket)
            if record["request"]["dataset"] != "frontend":
                raise ValueError("previous_frontend must be an accepted frontend run")
            entry = record["outputs"]["rep_baselines"]
            download_pinned(s3, *split_uri(entry["uri"]), entry, work / "previous" / "rep_baselines.parquet")
        yield work


def build(work, manifest, now):
    """Run silver then gold. Relative paths keep both run IDs independent of the temp directory."""
    local = fs.SubTreeFileSystem(str(work), fs.LocalFileSystem())
    silver_run, silver_paths = run_silver(["landing"], "silver", filesystem=local, now=now)
    previous = "previous/rep_baselines.parquet" if manifest["previous_frontend"] else None
    gold_paths = run_gold(silver_run, "gold", baselines=previous, filesystem=local, now=now)
    return {name: work / path for name, path in {**silver_paths, **gold_paths}.items()}


def receipt_inputs(manifest):
    return {"sessions": sorted(entry["path"] for entry in manifest["files"]),
            "previous_frontend": manifest["previous_frontend"]}


def process(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    _, names = output_tables("frontend")
    generated_at = datetime.now(timezone.utc)
    with staged_inputs(s3, manifest, bucket) as work:
        paths = build(work, manifest, generated_at)
        for name in names:
            upload(s3, *split_uri(output_uri(output, "frontend", name)), paths[name])
        run_ids = {"silver_run_id": paths["recordings"].parent.parent.name,
                   "gold_run_id": paths["session_rep_features"].parent.name}
    outputs = {name: object_info(s3, output_uri(output, "frontend", name)) for name in names}
    receipt = {"request": request, "attempt_id": attempt_id, "outputs": outputs,
               "image": os.environ.get("WORKFLOW_IMAGE", "local"), "inputs": receipt_inputs(manifest),
               **run_ids, "generated_at": generated_at.isoformat()}
    put_json(s3, bucket, prefix + "/processed.json", receipt)


def check_frontend(tables, previous):
    """One recording per session, and every complete previous baseline is kept unchanged."""
    recordings = tables["recordings"].num_rows
    baselines = {(row["participant_id"], row["exercise_id"]): row for row in tables["rep_baselines"].to_pylist()}
    kept = [row for row in previous
            if row["baseline_version"] == BASELINE_VERSION and row["n_reps_used"] >= N_CALIBRATION_REPS]
    if any(baselines.get((row["participant_id"], row["exercise_id"])) != row for row in kept):
        raise ValueError("A previous complete baseline changed")
    features = tables["session_rep_features"].to_pylist()
    return {"rows": {name: table.num_rows for name, table in tables.items()},
            "sessions": recordings, "reps": len(features),
            "participants": len({row["participant_id"] for row in features}),
            "carried_forward_baselines": len(kept)}


def verify(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    receipt, _ = get_json(s3, bucket, prefix + "/processed.json")
    check_identity(receipt, request, attempt_id)
    check_outputs(receipt, request, output)
    if receipt.get("inputs") != receipt_inputs(manifest):
        raise ValueError("Processed inputs do not match the request manifest")
    for entry in receipt["outputs"].values():
        if object_info(s3, entry["uri"]) != entry:
            raise ValueError("Processed output changed before verification")
    with staged_inputs(s3, manifest, bucket) as work:
        # Recompute from the same pinned sessions, baselines and timestamp; outputs must match exactly.
        expected = build(work, manifest, datetime.fromisoformat(receipt["generated_at"]))
        if expected["session_rep_features"].parent.name != receipt.get("gold_run_id"):
            raise ValueError("gold_run_id differs from a recomputation of the pinned inputs")
        tables = {}
        for name, entry in receipt["outputs"].items():
            path = download_pinned(s3, *split_uri(entry["uri"]), entry, work / "accepted" / f"{name}.parquet")
            tables[name] = pq.read_table(path)
            if not tables[name].equals(pq.read_table(expected[name]), check_metadata=True):
                raise ValueError(f"{name} differs from a recomputation of the pinned inputs")
        if tables["recordings"].num_rows != len(manifest["files"]):
            raise ValueError("Every landed session must become exactly one silver recording")
        previous = work / "previous" / "rep_baselines.parquet"
        summary = check_frontend(tables, pq.read_table(previous).to_pylist() if previous.exists() else [])
    summary.update(silver_run_id=receipt["silver_run_id"], gold_run_id=receipt["gold_run_id"])
    report = {**receipt, "verified": True, "summary": summary,
              "verified_at": datetime.now(timezone.utc).isoformat()}
    put_json(s3, bucket, prefix + "/verified.json", report)
