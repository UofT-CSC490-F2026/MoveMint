"""Build gold per-rep feature, baseline and split tables from silver Parquet."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import logging
import posixpath
from collections import defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.fs as fs
import pyarrow.parquet as pq

from .shared.config import LOCAL_CONFIG, GoldConfig
from .shared.dataset_mapper import resolve_filesystem
from .shared.features import FEATURE_CONSTANTS, apply_baselines, build_baselines, compute_rep_features
from .shared.gold_schema import (
    EXERCISE_ALIASES, FEATURE_SET_VERSION, GOLD_SCHEMA_VERSION, PARTICIPANT_SPLIT_SCHEMA,
    REP_BASELINE_SCHEMA, REP_FEATURES_SCHEMA, SPLIT_VERSION,
)
from .shared.gold_validation import validate_baselines, validate_features, validate_splits
from .shared.splits import assign_splits
from .shared.schema import EXERCISE_IDS

# Datasets of MoveMint users' own recordings. Never training data here: this pipeline can't see who agreed
# (patients.training_consent in the app's database). Using them would need that filter first.
APP_DATASETS = frozenset({"frontend"})


LOGGER = logging.getLogger("movemint.gold")
SILVER_TABLES = ("recordings", "pose_frames", "rep_annotations")
GOLD_TABLES = ("rep_features", "rep_baselines", "participant_splits")
EXERCISE_ID = "sit_to_stand"
_FRAME_COLUMNS = ["recording_id", "frame_index", "timestamp_ms", "pose_detected", "world_landmarks"]


def join_path(filesystem, *parts):
    """Join path parts for a local or S3 filesystem (the backend uses it too)."""
    if isinstance(filesystem, fs.LocalFileSystem):
        return str(Path(*parts))
    return posixpath.join(*parts)


def _exists(filesystem, path):
    return filesystem.get_file_info(path).type != fs.FileType.NotFound


def discover_datasets(filesystem, base):
    """Dataset folders under the silver base that contain all three silver tables."""
    infos = filesystem.get_file_info(fs.FileSelector(base, allow_not_found=False))
    names = sorted(info.base_name for info in infos if info.type == fs.FileType.Directory)
    return [name for name in names
            if all(_exists(filesystem, join_path(filesystem, base, name, f"{table}.parquet"))
                   for table in SILVER_TABLES)]


def read_silver(filesystem, base, dataset, frame_columns=_FRAME_COLUMNS):
    """Return (tables dict, metadata dict, [(path, size)]) for one silver dataset folder."""
    tables, files = {}, []
    for table in SILVER_TABLES:
        path = join_path(filesystem, base, dataset, f"{table}.parquet")
        if not _exists(filesystem, path):
            raise ValueError(f"{path}: missing silver table")
        columns = frame_columns if table == "pose_frames" else None
        tables[table] = pq.read_table(path, filesystem=filesystem, columns=columns)
        files.append((path, filesystem.get_file_info(path).size))
    raw = pq.read_schema(files[2][0], filesystem=filesystem).metadata or {}
    metadata = {key.decode("utf-8"): value.decode("utf-8") for key, value in raw.items()}
    for key in ("pose_model_version", "sensor", "schema_version"):
        if not metadata.get(key, "").strip():
            raise ValueError(f"{files[2][0]}: silver metadata {key} is required")
    return tables, metadata, files


def make_gold_run_id(files, now=None, prefix="gold"):
    now = datetime.now(timezone.utc) if now is None else now
    digest = hashlib.sha256("".join(f"{path}:{size}\n" for path, size in sorted(files)).encode("utf-8"))
    return f"{prefix}-{now.strftime('%Y%m%dT%H%M%SZ')}-{digest.hexdigest()[:8]}"


def _canonical_exercise(value, path):
    if value in EXERCISE_IDS:
        return value
    if value not in EXERCISE_ALIASES:
        raise ValueError(f"{path}: unknown exercise_id {value!r}")
    return EXERCISE_ALIASES[value]


def dataset_feature_rows(tables, metadata, dataset):
    """Compute one GoldRepFeatures row (without gold_run_id) per silver rep annotation."""
    recordings = {row["recording_id"]: row for row in tables["recordings"].to_pylist()}
    frames = defaultdict(list)
    for frame in tables["pose_frames"].to_pylist():
        frames[frame["recording_id"]].append(frame)
    for rows in frames.values():
        rows.sort(key=lambda frame: frame["frame_index"])
    pose_model_version = f"{metadata['pose_model_version']}|silver_v{metadata['schema_version']}"
    rows, annotations, resampled = [], {}, 0
    for annotation in tables["rep_annotations"].to_pylist():
        path = f"{dataset}.rep_annotations[{annotation['recording_id']}, {annotation['rep_index']}]"
        recording = recordings.get(annotation["recording_id"])
        if recording is None:
            raise ValueError(f"{path}: recording_id not in recordings")
        exercise_id = _canonical_exercise(recording["exercise_id"], path)
        if exercise_id != EXERCISE_ID:
            continue
        window = [frame for frame in frames.get(annotation["recording_id"], ())
                  if annotation["start_frame"] <= frame["frame_index"] < annotation["end_frame"]]
        values, was_resampled = compute_rep_features(window, annotation["start_ms"], annotation["end_ms"])
        resampled += was_resampled
        annotations[(annotation["recording_id"], annotation["rep_index"])] = annotation
        rows.append({
            "recording_id": annotation["recording_id"],
            "rep_index": annotation["rep_index"],
            "exercise_id": exercise_id,
            "participant_id": recording["participant_id"],
            "source_dataset": recording["source_dataset"],
            "sensor": metadata["sensor"],
            "camera_view": recording.get("camera_view"),
            "label_correct": annotation["correct"],
            "label_source": annotation["label_source"],
            "label_reviewed": annotation["reviewed"],
            **values,
            "knee_rom_ratio_to_baseline": None,
            "rep_duration_ratio_to_baseline": None,
            "knee_rom_pct_of_person_max": None,
            "trunk_lean_delta_deg": None,
            "knee_asymmetry_delta_deg": None,
            "feature_set_version": FEATURE_SET_VERSION,
            "pose_model_version": pose_model_version,
        })
    return rows, annotations, resampled


def read_previous_split(filesystem, output, previous=None):
    """Split rows from an explicit run directory, else from <output>/LATEST, else None."""
    if previous is None:
        latest = join_path(filesystem, output, "LATEST")
        if not _exists(filesystem, latest):
            return None
        with filesystem.open_input_stream(latest) as stream:
            previous = join_path(filesystem, output, stream.read().decode("utf-8").strip())
    path = join_path(filesystem, str(previous), "participant_splits.parquet")
    if not _exists(filesystem, path):
        raise ValueError(f"{path}: previous split not found")
    rows = pq.read_table(path, filesystem=filesystem).to_pylist()
    LOGGER.info("Carrying forward %d split rows from %s", len(rows), path)
    return rows


def run_gold(config: GoldConfig, *, datasets=None, previous_split=None, filesystem=None, now=None):
    """Write the three gold tables under <output>/<gold_run_id>/ and then update LATEST."""
    in_fs, base = resolve_filesystem(config.input_uri, filesystem)
    out_fs, output = resolve_filesystem(config.output_uri, filesystem)
    names = list(datasets) if datasets else discover_datasets(in_fs, base)
    feature_rows, annotations, files, provenance, skipped = [], {}, [], {}, {}
    for dataset in names:
        if dataset in APP_DATASETS:
            LOGGER.warning("Skipping %s: app recordings (training consent isn't checked here)", dataset)
            skipped[dataset] = "app recordings"
            continue
        tables, metadata, dataset_files = read_silver(in_fs, base, dataset)
        if metadata.get("segmentation") == "none" or tables["rep_annotations"].num_rows == 0:
            reason = "segmentation=none" if metadata.get("segmentation") == "none" else "0 rep annotations"
            LOGGER.warning("Skipping %s: %s", dataset, reason)
            skipped[dataset] = reason
            continue
        rows, dataset_annotations, resampled = dataset_feature_rows(tables, metadata, dataset)
        if not rows:
            reason = "no annotated sit_to_stand recordings"
            LOGGER.warning("Skipping %s: %s", dataset, reason)
            skipped[dataset] = reason
            continue
        LOGGER.info("%s: %d reps (%d usable, %d resampled)", dataset, len(rows),
                    sum(row["is_usable"] for row in rows), resampled)
        feature_rows += rows
        annotations.update(dataset_annotations)
        files += dataset_files
        provenance[dataset] = {"silver_schema_version": metadata["schema_version"],
                               "pose_model_version": metadata["pose_model_version"],
                               "sensor": metadata["sensor"],
                               "timestamp_source": metadata.get("timestamp_source"),
                               "reps": len(rows), "reps_resampled": resampled}
    if not feature_rows:
        raise ValueError(f"{base}: no dataset has sit-to-stand rep annotations")

    gold_run_id = make_gold_run_id(files, now)
    for row in feature_rows:
        row["gold_run_id"] = gold_run_id
    baselines = build_baselines(feature_rows)
    apply_baselines(feature_rows, baselines)

    participants = {}
    for row in feature_rows:
        dataset, labels = participants.setdefault(row["participant_id"], (row["source_dataset"], set()))
        if dataset != row["source_dataset"]:
            raise ValueError(f"participant {row['participant_id']}: appears in two datasets")
        labels.add(row["label_correct"])
    previous = read_previous_split(out_fs, output, previous_split)
    splits = assign_splits(participants, seed=config.split_seed, n_test=config.n_test_participants,
                           split_version=SPLIT_VERSION, previous=previous, created_at=now)

    validate_features(feature_rows, annotations)
    validate_baselines(baselines)
    validate_splits(splits, feature_rows)

    metadata = {
        "gold_schema_version": GOLD_SCHEMA_VERSION,
        "gold_run_id": gold_run_id,
        "silver_input": config.input_uri,
        "datasets": json.dumps(provenance, sort_keys=True),
        "skipped_datasets": json.dumps(skipped, sort_keys=True),
        "feature_set_version": FEATURE_SET_VERSION,
        **{f"feature_{key}": value for key, value in FEATURE_CONSTANTS.items()},
    }
    outputs = {}
    for name, rows, schema in (("rep_features", feature_rows, REP_FEATURES_SCHEMA),
                               ("rep_baselines", baselines, REP_BASELINE_SCHEMA),
                               ("participant_splits", splits, PARTICIPANT_SPLIT_SCHEMA)):
        table = pa.Table.from_pylist(rows, schema=schema)
        table.validate(full=True)
        merged = {**(schema.metadata or {}), **{k.encode(): v.encode() for k, v in metadata.items()}}
        outputs[name] = (join_path(out_fs, output, gold_run_id, f"{name}.parquet"),
                         table.replace_schema_metadata(merged))
    for path, _ in outputs.values():
        if _exists(out_fs, path):
            raise FileExistsError(f"Output already exists: {path}")
    out_fs.create_dir(join_path(out_fs, output, gold_run_id), recursive=True)
    for path, table in outputs.values():
        pq.write_table(table, path, filesystem=out_fs, compression="zstd")
    with out_fs.open_output_stream(join_path(out_fs, output, "LATEST")) as stream:
        stream.write(f"{gold_run_id}\n".encode("utf-8"))
    return {name: path for name, (path, _) in outputs.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build gold sit-to-stand rep tables from silver Parquet.")
    parser.add_argument("silver_base", nargs="?",
                        help="Silver base directory or URI holding one folder per dataset")
    parser.add_argument("--output", help="Gold output base directory or URI")
    parser.add_argument("--datasets", nargs="+", help="Dataset folder names (default: all)")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--n-test", type=int)
    parser.add_argument("--previous-split", help="Gold run directory whose split roles are kept "
                                                 "(default: <output>/LATEST)")
    parser.add_argument("--config", type=Path, default=LOCAL_CONFIG,
                        help="Settings file (defaults to data_pipeline/envs/.env.configs.local)")
    parser.add_argument("--env-only", action="store_true",
                        help="Read settings only from process environment variables")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        overrides = {
            "GOLD_INPUT_URI": args.silver_base,
            "GOLD_OUTPUT_URI": args.output,
            "GOLD_SPLIT_SEED": args.seed,
            "GOLD_N_TEST_PARTICIPANTS": args.n_test,
        }
        config = GoldConfig.load(None if args.env_only else args.config,
                                 overrides={key: str(value) for key, value in overrides.items()
                                            if value is not None})
        paths = run_gold(config, datasets=args.datasets, previous_split=args.previous_split)
        for name, path in paths.items():
            LOGGER.info("Saved %s: %s", name, path)
    except Exception as exc:
        LOGGER.error("Gold failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
