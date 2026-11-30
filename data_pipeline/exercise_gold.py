"""Gold measurements for balance trials and supplied arm/leg repetitions.

Two tables, one grain each: movement_features holds repetitions (rep_index always set),
balance_trials holds complete recorded trials (no rep_index, no labels; not inferred
successful holds). Arm-raise reps (ARM_EXERCISES) also get the moving arm's measurements
from shared/arm_features, side-leg-abduction reps the moving leg's from shared/leg_features;
other reps leave those columns null. Rep labels stay null without source annotations.
No sit-to-stand features or personal normality baselines are reused for these exercises.
"""

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .shared.arm_features import ARM_FEATURES, arm_measurements
from .shared.leg_features import LEG_FEATURES, leg_measurements
from .shared.exercise_sources import EXERCISE_SOURCES
from .shared.splits import assign_splits
from .shared.gold_schema import PARTICIPANT_SPLIT_SCHEMA


VERSION = "exercise_measurements_v4"  # adds moving-leg abduction features
EXERCISE_KINDS = {exercise: spec["kind"] for exercise, spec in EXERCISE_SOURCES.items()} | {"side_leg_raise": "rep"}
ARM_EXERCISES = frozenset({"shoulder_abduction"})
FLOATS = (
    "left_shoulder_min_deg", "left_shoulder_max_deg", "left_shoulder_rom_deg",
    "right_shoulder_min_deg", "right_shoulder_max_deg", "right_shoulder_rom_deg",
    "median_upper_arm_length_m",
    "left_hip_min_deg", "left_hip_max_deg", "left_hip_rom_deg",
    "right_hip_min_deg", "right_hip_max_deg", "right_hip_rom_deg",
    "left_knee_min_deg", "left_knee_max_deg", "left_knee_rom_deg",
    "right_knee_min_deg", "right_knee_max_deg", "right_knee_rom_deg",
    "trunk_lean_max_deg", "ankle_height_difference_max_m",
    "pelvis_sway_ml_std_m", "pelvis_sway_ap_std_m", "pelvis_path_xz_m",
    "pelvis_mean_speed_xz_m_s", "median_thigh_length_m", "median_shank_length_m",
)
GOLD_SCHEMA_VERSION = "exercise_v5"  # v5: balance trials move to their own table
POLICIES = {b"gold_schema_version": GOLD_SCHEMA_VERSION.encode(), b"feature_set_version": VERSION.encode(),
            b"sway_policy": b"measured hip midpoint in sensor frame; x=ML z=AP; adjacent valid frames only"}
FEATURE_SCHEMA = pa.schema([
    pa.field("recording_id", pa.string(), False), pa.field("rep_index", pa.int32(), False),
    pa.field("exercise_id", pa.string(), False), pa.field("participant_id", pa.string(), False),
    pa.field("source_dataset", pa.string(), False), pa.field("window_kind", pa.string(), False),
    pa.field("boundary_source", pa.string(), False),
    *[pa.field(name, pa.int64(), False) for name in ("start_frame", "end_frame", "start_ms", "end_ms", "duration_ms")],
    pa.field("label_correct", pa.bool_()), pa.field("label_source", pa.string()),
    pa.field("n_frames", pa.int32(), False), pa.field("valid_frame_fraction", pa.float32(), False),
    pa.field("is_usable", pa.bool_(), False), pa.field("exclusion_reason", pa.string()),
    *[pa.field(name, pa.float32()) for name in FLOATS],
    pa.field("arm_moving_side", pa.string()),
    *[pa.field(name, pa.float32()) for name in ARM_FEATURES],
    pa.field("leg_moving_side", pa.string()),
    *[pa.field(name, pa.float32()) for name in LEG_FEATURES],
    pa.field("feature_set_version", pa.string(), False), pa.field("gold_run_id", pa.string(), False),
], metadata=POLICIES)
TRIAL_SCHEMA = pa.schema([
    pa.field("recording_id", pa.string(), False), pa.field("exercise_id", pa.string(), False),
    pa.field("participant_id", pa.string(), False), pa.field("source_dataset", pa.string(), False),
    pa.field("boundary_source", pa.string(), False),
    *[pa.field(name, pa.int64(), False) for name in ("start_frame", "end_frame", "start_ms", "end_ms", "duration_ms")],
    pa.field("n_frames", pa.int32(), False), pa.field("valid_frame_fraction", pa.float32(), False),
    pa.field("is_usable", pa.bool_(), False), pa.field("exclusion_reason", pa.string()),
    *[pa.field(name, pa.float32()) for name in FLOATS],
    pa.field("feature_set_version", pa.string(), False), pa.field("gold_run_id", pa.string(), False),
], metadata={**POLICIES, b"balance_policy": b"complete recording; no inferred successful hold or correctness label"})
SPLIT_VERSION = "exercise_seeded_split_v2"
SPLIT_SCHEMA = pa.schema([
    pa.field("exercise_id", pa.string(), False), *PARTICIPANT_SPLIT_SCHEMA,
], metadata={b"split_version": SPLIT_VERSION.encode(), b"split_method": b"shared.splits.assign_splits"})


def exercise_splits(rows, *, seed=490, n_test=2, previous=None, created_at=None):
    """Use STS's seeded per-dataset draw and LOSO folds, separately per exercise.

    Unlabelled/single-class sources retain the shared splitter's evaluation-only
    policy, including its explicit KINECAL fraction. Previous roles are immutable.
    """
    if type(n_test) is not int or n_test < 1:
        raise ValueError("n_test must be an integer >= 1")
    previous = previous or []
    if any(r.get("split_version") != SPLIT_VERSION or not r.get("exercise_id") for r in previous):
        raise ValueError("Previous exercise split is incompatible; explicitly create a fresh seeded split")
    keys = [(r["exercise_id"], r["participant_id"]) for r in previous]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate previous exercise participant split")
    now = created_at or datetime.now(timezone.utc)
    groups = defaultdict(dict)
    for row in rows:
        participants = groups[row["exercise_id"]]
        source, labels = participants.setdefault(row["participant_id"], (row["source_dataset"], set()))
        if source != row["source_dataset"]:
            raise ValueError("Participant appears in two datasets within an exercise")
        if row["label_correct"] is not None:
            labels.add(row["label_correct"])
    splits = []
    for exercise in sorted(set(groups) | {r["exercise_id"] for r in previous}):
        assigned = assign_splits(groups[exercise], seed=seed, n_test=n_test, split_version=SPLIT_VERSION,
                                 previous=[{k: v for k, v in r.items() if k != "exercise_id"}
                                           for r in previous if r["exercise_id"] == exercise], created_at=now)
        for source in {dataset for dataset, _ in groups[exercise].values()}:
            current = [r for r in assigned if r["participant_id"] in groups[exercise] and r["source_dataset"] == source]
            labels = set().union(*(labels for dataset, labels in groups[exercise].values() if dataset == source))
            if len(labels) >= 2 and not any(r["split_role"] == "test" for r in current):
                raise ValueError(f"{exercise}/{source}: too few participants for a held-out test set; add participants or explicitly revise the split")
        splits.extend({"exercise_id": exercise, **r} for r in assigned)
    return splits


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def gold_provenance(gold_dir):
    """What identifies an exercise gold folder: its one gold run ID and feature set, and table checksums."""
    gold_dir = Path(gold_dir)
    features = pq.read_table(gold_dir / "movement_features.parquet", columns=["gold_run_id", "feature_set_version"])
    run_ids, versions = (set(features[c].to_pylist()) for c in ("gold_run_id", "feature_set_version"))
    if len(run_ids) != 1 or len(versions) != 1:
        raise ValueError(f"{gold_dir}: movement_features must hold exactly one gold run and feature set, "
                         f"found {sorted(run_ids)} and {sorted(versions)}")
    return {"gold_run_id": run_ids.pop(), "feature_set_version": versions.pop(),
            "sha256": {f"{name}.parquet": sha256(gold_dir / f"{name}.parquet")
                       for name in ("movement_features", "participant_splits")}}


def finite(value):
    return float(value) if value is not None and math.isfinite(float(value)) else None


def angle(a, b, c):
    u, v = a - b, c - b
    denom = np.linalg.norm(u) * np.linalg.norm(v)
    return math.degrees(math.acos(float(np.clip(np.dot(u, v) / denom, -1, 1)))) if denom > 1e-8 else None


def measurements(frames, exercise_id=None):
    signals = defaultdict(list)
    pelvis, times, indices = [], [], []
    valid = 0
    for f in frames:
        points = {p["joint_id"]: np.array([p[a] for a in "xyz"], dtype=float)
                  for p in f["world_landmarks"] or ()
                  if (p.get("visibility") is None or p["visibility"] >= 0.5)
                  and (p.get("presence") is None or p["presence"] >= 0.5)}
        required = ((11, 12, 13, 14, 23, 24) if exercise_id == "shoulder_abduction"
                    else (11, 12, 23, 24, 25, 26, 27, 28))
        if not f["pose_detected"] or not all(j in points and np.isfinite(points[j]).all() for j in required):
            continue
        valid += 1
        for side, shoulder, elbow, hip in (("left", 11, 13, 23), ("right", 12, 14, 24)):
            if all(j in points for j in (shoulder, elbow, hip)):
                value = angle(points[hip], points[shoulder], points[elbow])
                if value is not None:
                    signals[f"{side}_shoulder"].append(value)
                signals["upper_arm"].append(np.linalg.norm(points[shoulder] - points[elbow]))
        for side, shoulder, hip, knee, ankle in (("left", 11, 23, 25, 27), ("right", 12, 24, 26, 28)):
            if not all(j in points for j in (shoulder, hip, knee, ankle)):
                continue
            for joint, triplet in (("hip", (shoulder, hip, knee)), ("knee", (hip, knee, ankle))):
                value = angle(*(points[j] for j in triplet))
                if value is not None:
                    signals[f"{side}_{joint}"].append(value)
            signals["thigh"].append(np.linalg.norm(points[hip] - points[knee]))
            signals["shank"].append(np.linalg.norm(points[knee] - points[ankle]))
        trunk = (points[11] + points[12] - points[23] - points[24]) / 2
        if np.linalg.norm(trunk) > 1e-8:
            signals["lean"].append(math.degrees(math.acos(float(np.clip(-trunk[1] / np.linalg.norm(trunk), -1, 1)))))
        if 27 in points and 28 in points:
            signals["ankle_difference"].append(abs(points[27][1] - points[28][1]))
        offset = f.get("hip_world_offset")
        if offset and all(math.isfinite(offset[a]) for a in "xyz"):
            pelvis.append([offset["x"], offset["z"]])
            times.append(f["timestamp_ms"] / 1000)
            indices.append(f["frame_index"])
    result = dict.fromkeys(FLOATS)
    for joint in ("left_shoulder", "right_shoulder", "left_hip", "right_hip", "left_knee", "right_knee"):
        values = signals[joint]
        if values:
            result.update({f"{joint}_min_deg": min(values), f"{joint}_max_deg": max(values),
                           f"{joint}_rom_deg": max(values) - min(values)})
    for target, source, operation in (("trunk_lean_max_deg", "lean", max),
                                       ("ankle_height_difference_max_m", "ankle_difference", max),
                                       ("median_thigh_length_m", "thigh", np.median),
                                       ("median_upper_arm_length_m", "upper_arm", np.median),
                                       ("median_shank_length_m", "shank", np.median)):
        if signals[source]:
            result[target] = operation(signals[source])
    if len(pelvis) > 1:
        p, t, idx = np.array(pelvis), np.array(times), np.array(indices)
        result["pelvis_sway_ml_std_m"], result["pelvis_sway_ap_std_m"] = p.std(axis=0)
        dt = np.diff(t)
        adjacent = (np.diff(idx) == 1) & (dt > 0) & (dt <= 0.2)
        if adjacent.any():
            path = np.linalg.norm(np.diff(p, axis=0), axis=1)[adjacent].sum()
            result["pelvis_path_xz_m"] = path
            result["pelvis_mean_speed_xz_m_s"] = path / dt[adjacent].sum()
    fraction = valid / len(frames) if frames else 0.0
    reason = "missing_required_joints" if fraction < 0.8 else None
    bones = (("median_upper_arm_length_m",) if exercise_id == "shoulder_abduction"
             else ("median_thigh_length_m", "median_shank_length_m"))
    if not reason and any(result[k] is None or not 0.1 <= result[k] <= 0.8 for k in bones):
        reason = "implausible_bone_scale"
    return {k: finite(v) for k, v in result.items()}, fraction, reason


def build_gold(silver, output, *, run_id, seed=490, n_test=2, previous_split=None, created_at=None):
    rows = []
    for folder in sorted(p for p in Path(silver).iterdir() if p.is_dir()):
        recordings = pq.read_table(folder / "recordings.parquet").to_pylist()
        by_recording, annotations = defaultdict(list), defaultdict(list)
        for f in pq.read_table(folder / "pose_frames.parquet").to_pylist():
            by_recording[f["recording_id"]].append(f)
        for a in pq.read_table(folder / "rep_annotations.parquet").to_pylist():
            annotations[a["recording_id"]].append(a)
        for r in recordings:
            kind = EXERCISE_KINDS[r["exercise_id"]]
            frames = sorted(by_recording[r["recording_id"]], key=lambda f: f["frame_index"])
            if kind == "rep":
                windows = annotations[r["recording_id"]]
                if not windows:
                    raise ValueError(f"{r['recording_id']}: exercise requires supplied segmented repetitions")
            else:
                if annotations[r["recording_id"]]:
                    raise ValueError("Balance trials must not carry invented form labels")
                windows = [{"rep_index": None, "start_frame": 0, "end_frame": r["frame_count"],
                            "start_ms": 0, "end_ms": r["duration_ms"], "correct": None, "label_source": None}]
            for w in windows:
                window = [f for f in frames if w["start_frame"] <= f["frame_index"] < w["end_frame"]]
                values, fraction, reason = measurements(window, r["exercise_id"])
                arm = dict.fromkeys(ARM_FEATURES)
                side = None
                if r["exercise_id"] in ARM_EXERCISES:
                    arm, side, _ = arm_measurements(window)
                    if reason is None and (side is None or arm["arm_peak_elevation_deg"] is None):
                        reason = "missing_arm_joints"
                leg, leg_side = dict.fromkeys(LEG_FEATURES), None
                if r["exercise_id"] == "side_leg_raise":
                    leg, leg_side, coverage = leg_measurements(window)
                    fraction = min(fraction, coverage)
                    if reason is None and (leg_side is None or any(v is None for v in leg.values())):
                        reason = "missing_leg_joints"
                duration = w["end_ms"] - w["start_ms"]
                reason = "too_short" if duration < 500 else reason
                rows.append({"recording_id": r["recording_id"], "rep_index": w["rep_index"],
                             "exercise_id": r["exercise_id"], "participant_id": r["participant_id"],
                             "source_dataset": r["source_dataset"], "window_kind": kind,
                             "boundary_source": "source_recording" if kind == "trial" else "dataset_segmented",
                             **{k: w[k] for k in ("start_frame", "end_frame", "start_ms", "end_ms")},
                             "duration_ms": duration, "label_correct": w["correct"], "label_source": w["label_source"],
                             "n_frames": len(window), "valid_frame_fraction": fraction,
                             "is_usable": reason is None, "exclusion_reason": reason, **values,
                             "arm_moving_side": side, **{k: finite(v) for k, v in arm.items()},
                             "leg_moving_side": leg_side, **{k: finite(v) for k, v in leg.items()},
                             "feature_set_version": VERSION, "gold_run_id": run_id})
    if not rows:
        raise ValueError("No selected exercise windows")
    keys = [(r["recording_id"], r["rep_index"]) for r in rows]
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate gold windows")
    previous = pq.read_table(previous_split).to_pylist() if previous_split is not None else None
    splits = exercise_splits(rows, seed=seed, n_test=n_test, previous=previous, created_at=created_at)
    dictionary = [{"feature": name, "unit": "degrees" if name.endswith("_deg") else "m/s" if name.endswith("_s")
                   else "torso lengths" if name.endswith("_norm") else "metres"}
                  for name in (*FLOATS, *ARM_FEATURES, *LEG_FEATURES)]
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    reps = [r for r in rows if r["window_kind"] == "rep"]
    trials = [{name: r[name] for name in TRIAL_SCHEMA.names} for r in rows if r["window_kind"] == "trial"]
    tables = {"movement_features": pa.Table.from_pylist(reps, schema=FEATURE_SCHEMA),
              "balance_trials": pa.Table.from_pylist(trials, schema=TRIAL_SCHEMA),
              "participant_splits": pa.Table.from_pylist(splits, schema=SPLIT_SCHEMA),
              "feature_dictionary": pa.Table.from_pylist(dictionary)}
    paths = {}
    for name, table in tables.items():
        table.validate(full=True)
        path = output / f"{name}.parquet"
        if path.exists():
            raise FileExistsError(path)
        pq.write_table(table, path, compression="zstd")
        paths[name] = path
    return paths


def main(argv=None):
    """Build local exercise gold; cloud runs use infra's exercise_gold workflow."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--silver", required=True, type=Path, help="Parent of canonical silver dataset folders")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--n-test", type=int, default=2)
    parser.add_argument("--previous-split", type=Path, help="Previous exercise participant_splits.parquet; omit for a fresh split")
    args = parser.parse_args(argv)
    for name, path in build_gold(args.silver, args.output, run_id=args.run_id, seed=args.seed,
                                n_test=args.n_test, previous_split=args.previous_split).items():
        print(f"{name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
