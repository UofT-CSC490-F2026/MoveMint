"""Build movement sidecars while preserving frozen gold labels and splits."""

import argparse
from collections import defaultdict
from collections.abc import Sequence
import logging
from pathlib import Path
import shutil

import pyarrow as pa
import pyarrow.parquet as pq

from a2.pipelines.shared.movement_features import SCHEMA, VERSION, compute_movement_features

from .contracts import rep_key
from .data import load_gold
from .paths import ROOT, latest_gold_run
from .storage import sha256, write_json

FRAME_COLUMNS = [
    "recording_id", "frame_index", "timestamp_ms", "pose_detected", "world_landmarks",
]
FROZEN_TABLES = ("rep_features.parquet", "participant_splits.parquet", "rep_baselines.parquet")


def _read_frames(path: Path) -> dict[str, list[dict]]:
    frames = defaultdict(list)
    for frame in pq.read_table(path, columns=FRAME_COLUMNS).to_pylist():
        frames[frame["recording_id"]].append(frame)
    for recording in frames.values():
        recording.sort(key=lambda frame: frame["frame_index"])
    return frames


def _measure_annotations(annotations: list[dict], frames: dict[str, list[dict]]) -> list[dict]:
    rows = []
    for rep in annotations:
        window = [
            frame for frame in frames[rep["recording_id"]]
            if rep["start_frame"] <= frame["frame_index"] < rep["end_frame"]
        ]
        rows.append({
            "recording_id": rep["recording_id"],
            "rep_index": rep["rep_index"],
            **compute_movement_features(window, rep["start_ms"], rep["end_ms"]),
        })
    return rows


def build(gold: Path, silver: Path, output: Path) -> int:
    """Write one immutable sidecar run and return the number of measured reps."""
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")
    frozen = load_gold(gold)
    keys = set(zip(frozen.recording_id, frozen.rep_index))
    rows, inputs = [], []
    for directory in sorted(silver.iterdir()):
        annotations_path = directory / "rep_annotations.parquet"
        if not annotations_path.exists():
            continue
        annotations = [
            row for row in pq.read_table(annotations_path).to_pylist()
            if rep_key(row) in keys
        ]
        if not annotations:
            continue
        frame_path = directory / "pose_frames.parquet"
        rows.extend(_measure_annotations(annotations, _read_frames(frame_path)))
        inputs.extend(
            {"path": str(path.resolve()), "sha256": sha256(path)}
            for path in (frame_path, annotations_path)
        )
    found = [rep_key(row) for row in rows]
    if len(found) != len(set(found)) or set(found) != keys:
        raise ValueError("Silver keys must match frozen gold exactly, without duplicates")

    output.mkdir(parents=True)
    for name in FROZEN_TABLES:
        shutil.copyfile(gold / name, output / name)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), output / "movement_features.parquet")
    write_json(output / "movement-provenance.json", {
        "version": VERSION, "gold": str(gold.resolve()), "inputs": inputs,
    })
    return len(rows)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-run", type=Path)
    parser.add_argument("--silver", type=Path, default=ROOT / "a2/data/sample-clean-data")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        gold = args.gold_run if args.gold_run is not None else latest_gold_run()
        count = build(gold, args.silver, args.output)
    except (ValueError, OSError, KeyError, TypeError) as error:
        logging.error("%s", error)
        return 1
    print(f"Wrote {count} movement feature rows to {args.output}")
    return 0
