"""Silver-to-gold processing and verification from accepted, version-pinned silver runs.

Besides the gold tables, gold writes the movement sidecar (movement_features) and, when the
request asks, synthetic faulty reps made from train-pool reps (synthetic_train_pool), so
every training run on this gold fits the same pinned file.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import tempfile

import pyarrow.fs as fs
import pyarrow.parquet as pq

from data_pipeline.gold import run_gold
from data_pipeline.shared.config import GoldConfig
from data_pipeline.shared.gold_schema import EXERCISE_ALIASES, SPLIT_VERSION
from data_pipeline.shared.movement_features import measure_silver
from data_pipeline.synthetic import LANDMARK_FAULTS, run as make_synthetic
from .workflow_worker import (
    OUTPUT_FILES, SILVER_DATASETS, check_identity, check_outputs, check_reference, check_source_files, download_pinned, get_json,
    object_info, output_tables, put_json, read_success, split_uri, upload, validate_request,
)


SYNTHETIC_KEYS = {"faults", "per_fault", "seed"}
# The YouTube manifest says which participants are AI-generated; their reps are never perturbed.
SYNTHETIC_FILES = {"youtube_manifest.json"}


def check_synthetic(manifest, request, raw_bucket):
    """synthetic is null, or generator settings plus the pinned YouTube manifest."""
    if "synthetic" not in manifest:
        raise ValueError("synthetic must be generator settings or explicitly null")
    settings = manifest["synthetic"]
    if settings is None:
        if "files" in manifest or "raw_uri" in manifest:
            raise ValueError("Gold takes source files only for synthetic faults")
        return
    validate_synthetic_settings(settings)
    check_source_files(manifest, request, raw_bucket)
    if {entry["path"] for entry in manifest["files"]} != SYNTHETIC_FILES:
        raise ValueError(f"Synthetic faults need exactly these source files: {sorted(SYNTHETIC_FILES)}")


def validate_synthetic_settings(settings):
    if not isinstance(settings, dict) or set(settings) != SYNTHETIC_KEYS:
        raise ValueError(f"synthetic must have exactly these fields: {sorted(SYNTHETIC_KEYS)}")
    faults = settings["faults"]
    if (not isinstance(faults, list) or not faults or len(set(faults)) != len(faults)
            or not set(faults) <= set(LANDMARK_FAULTS)):
        raise ValueError(f"synthetic faults must be distinct names from {LANDMARK_FAULTS}")
    for name, minimum in (("per_fault", 1), ("seed", 0)):
        if type(settings[name]) is not int or settings[name] < minimum:
            raise ValueError(f"synthetic {name} must be an integer >= {minimum}")
    return settings



def load_manifest(s3, request, raw_bucket, cleaned_bucket, *, dataset="gold"):
    validate_request(request)
    if request["dataset"] != dataset:
        raise ValueError("Expected a gold request")
    bucket, key = split_uri(request["manifest_uri"])
    if bucket != raw_bucket or key != f"uploads/{request['run_id']}/request.json":
        raise ValueError("Manifest must belong to this environment and run")
    manifest, content = get_json(s3, bucket, key, request["manifest_version"])
    if hashlib.sha256(content).hexdigest() != request["manifest_sha256"]:
        raise ValueError("Request manifest SHA-256 mismatch")
    if manifest.get("schema_version") != 1 or any(manifest.get(name) != request[name] for name in ("run_id", "dataset")):
        raise ValueError("Manifest identity does not match run request")
    runs = manifest.get("silver_runs")
    if not isinstance(runs, list) or not runs:
        raise ValueError("At least one accepted silver run is required")
    for ref in runs:
        check_reference(ref, cleaned_bucket)
    if len({ref["run_id"] for ref in runs}) != len(runs):
        raise ValueError("Duplicate silver run")
    if manifest.get("previous_gold") is not None:
        check_reference(manifest["previous_gold"], cleaned_bucket)
    elif "previous_gold" not in manifest:
        raise ValueError("previous_gold must be a pinned gold run or explicitly null (fresh split)")
    for name, minimum in (("split_seed", 0), ("n_test_participants", 1)):
        if type(manifest.get(name)) is not int or manifest[name] < minimum:
            raise ValueError(f"{name} must be an integer >= {minimum}")
    if dataset == "gold":
        check_synthetic(manifest, request, raw_bucket)
    return manifest


@contextmanager
def staged_inputs(s3, manifest, cleaned_bucket):
    """Download pinned silver tables to silver/<folder>/ and any previous split to previous/."""
    with tempfile.TemporaryDirectory(prefix="movemint-gold-") as directory:
        root = Path(directory)
        folders = set()
        for ref in manifest["silver_runs"]:
            record = read_success(s3, ref, cleaned_bucket)
            if record["request"]["dataset"] not in SILVER_DATASETS:
                raise ValueError(f"Gold input must be a silver run: {ref['run_id']}")
            folder, names = output_tables(record["request"]["dataset"])
            if folder in folders:
                raise ValueError(f"Only one accepted run per silver dataset: {folder}")
            folders.add(folder)
            for name in names:
                entry = record["outputs"][name]
                download_pinned(s3, *split_uri(entry["uri"]), entry, root / "silver" / folder / f"{name}.parquet")
        if manifest["previous_gold"] is not None:
            record = read_success(s3, manifest["previous_gold"], cleaned_bucket)
            if record["request"]["dataset"] != manifest["dataset"]:
                raise ValueError("previous_gold must be an accepted run of the same gold workflow")
            entry = record["outputs"]["participant_splits"]
            download_pinned(s3, *split_uri(entry["uri"]), entry, root / "previous" / "participant_splits.parquet")
        if manifest.get("synthetic") is not None:
            bucket, prefix = split_uri(manifest["raw_uri"])
            for entry in manifest["files"]:
                download_pinned(s3, bucket, f"{prefix}/{entry['path']}", entry, root / "sources" / entry["path"])
        yield root


def build_gold(root, manifest, now):
    """Run the gold pipeline on staged inputs. Relative paths keep gold_run_id independent of the temp directory.

    Then measure the movement sidecar for every gold rep and, if requested, make synthetic faults."""
    local = fs.SubTreeFileSystem(str(root), fs.LocalFileSystem())
    config = GoldConfig("silver", "gold", manifest["split_seed"], manifest["n_test_participants"])
    paths = run_gold(config, previous_split="previous" if manifest["previous_gold"] else None,
                     filesystem=local, now=now)
    paths = {name: root / path for name, path in paths.items()}
    gold = paths["rep_features"].parent
    keys = pq.read_table(paths["rep_features"], columns=["recording_id", "rep_index"]).to_pylist()
    sidecar, _ = measure_silver(root / "silver", [(row["recording_id"], row["rep_index"]) for row in keys])
    paths["movement_features"] = gold / "movement_features.parquet"
    pq.write_table(sidecar, paths["movement_features"])
    settings = manifest.get("synthetic")
    if settings is not None:
        paths["synthetic_train_pool"] = gold / "synthetic_train_pool.parquet"
        _, synthetic = make_synthetic(gold, root / "silver", paths["synthetic_train_pool"], seed=settings["seed"],
                                      per_fault=settings["per_fault"], faults=tuple(settings["faults"]),
                                      roles=("train_pool",), manifest=root / "sources" / "youtube_manifest.json")
        if synthetic.empty:
            raise ValueError("No synthetic faults could be made: no train-pool participant has a correct rep "
                             "beyond their reference reps")
    return paths


def receipt_inputs(manifest):
    inputs = {name: manifest[name] for name in ("silver_runs", "previous_gold", "split_seed", "n_test_participants")}
    if manifest["dataset"] == "gold":
        inputs.update(synthetic=manifest["synthetic"], files=manifest.get("files"))
    return inputs


def process(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    folder, files = OUTPUT_FILES["gold"]
    generated_at = datetime.now(timezone.utc)
    with staged_inputs(s3, manifest, bucket) as root:
        paths = build_gold(root, manifest, generated_at)
        for name in paths:
            upload(s3, bucket, f"{prefix}/{folder}/{files[name]}", paths[name])
        gold_run_id = paths["rep_features"].parent.name
    outputs = {name: object_info(s3, f"{output}/{folder}/{files[name]}") for name in paths}
    receipt = {"request": request, "attempt_id": attempt_id, "outputs": outputs,
               "image": os.environ.get("WORKFLOW_IMAGE", "local"), "inputs": receipt_inputs(manifest),
               "gold_run_id": gold_run_id, "generated_at": generated_at.isoformat()}
    put_json(s3, bucket, prefix + "/processed.json", receipt)


def check_gold(root, tables, previous):
    """Every staged silver rep has one feature row, and previous split rows are kept unchanged."""
    expected = set()
    for dataset in sorted(path.name for path in (root / "silver").iterdir()):
        base = root / "silver" / dataset
        annotations = pq.read_table(base / "rep_annotations.parquet")
        metadata = annotations.schema.metadata or {}
        if metadata.get(b"segmentation") == b"none" or annotations.num_rows == 0:
            continue
        exercises = {row["recording_id"]: EXERCISE_ALIASES.get(row["exercise_id"])
                     for row in pq.read_table(base / "recordings.parquet", columns=["recording_id", "exercise_id"]).to_pylist()}
        expected |= {(row["recording_id"], row["rep_index"]) for row in annotations.to_pylist()
                     if exercises.get(row["recording_id"]) == "sit_to_stand"}
    features = tables["rep_features"].to_pylist()
    if {(row["recording_id"], row["rep_index"]) for row in features} != expected or len(features) != len(expected):
        raise ValueError("Gold features do not cover every staged silver rep exactly once")
    splits = {row["participant_id"]: row for row in tables["participant_splits"].to_pylist()}
    kept = [row for row in previous if row["split_version"] == SPLIT_VERSION]
    if any(splits.get(row["participant_id"]) != row for row in kept):
        raise ValueError("A previous participant's split role changed")
    summary = {"rows": {name: table.num_rows for name, table in tables.items()}, "datasets": {},
               "carried_forward_participants": len(kept)}
    for row in features:
        counts = summary["datasets"].setdefault(row["source_dataset"], {"reps": 0, "usable": 0, "correct": 0})
        counts["reps"] += 1
        counts["usable"] += row["is_usable"]
        counts["correct"] += row["label_correct"]
    for row in splits.values():
        roles = summary["datasets"].setdefault(row["source_dataset"], {}).setdefault("split_roles", {})
        roles[row["split_role"]] = roles.get(row["split_role"], 0) + 1
    if "movement_features" in tables:
        measured = tables["movement_features"].select(["recording_id", "rep_index"]).to_pylist()
        if sorted((row["recording_id"], row["rep_index"]) for row in measured) != sorted(expected):
            raise ValueError("The movement sidecar does not cover every gold rep exactly once")
    if "synthetic_train_pool" in tables:
        synthetic = tables["synthetic_train_pool"].to_pandas()
        roles = {row["participant_id"]: row["split_role"] for row in splits.values()}
        if synthetic.empty or set(synthetic.participant_id.map(roles)) != {"train_pool"}:
            raise ValueError("Synthetic faults must come from train-pool participants only")
        summary["synthetic_faults"] = {fault: int(count) for fault, count in
                                       synthetic.synthetic_fault.value_counts().sort_index().items()}
    return summary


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
    with staged_inputs(s3, manifest, bucket) as root:
        # Recompute from the same pinned inputs and timestamp; the persisted tables must match exactly.
        expected = build_gold(root, manifest, datetime.fromisoformat(receipt["generated_at"]))
        if expected["rep_features"].parent.name != receipt.get("gold_run_id"):
            raise ValueError("gold_run_id differs from a recomputation of the pinned inputs")
        if set(receipt["outputs"]) != set(expected):
            raise ValueError("Processed outputs differ from what the request makes")
        tables = {}
        for name, entry in receipt["outputs"].items():
            path = download_pinned(s3, *split_uri(entry["uri"]), entry, root / "accepted" / f"{name}.parquet")
            tables[name] = pq.read_table(path)
            if not tables[name].equals(pq.read_table(expected[name]), check_metadata=True):
                raise ValueError(f"{name} differs from a recomputation of the pinned inputs")
        previous = root / "previous" / "participant_splits.parquet"
        summary = check_gold(root, tables, pq.read_table(previous).to_pylist() if previous.exists() else [])
    summary["gold_run_id"] = receipt["gold_run_id"]
    report = {**receipt, "verified": True, "summary": summary,
              "verified_at": datetime.now(timezone.utc).isoformat()}
    put_json(s3, bucket, prefix + "/verified.json", report)
