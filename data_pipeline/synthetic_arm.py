"""Synthetic faulty arm raises (shoulder abduction) made by moving the joints of correct reps.

Each synthetic rep starts from one real, correct rep that is not one of the person's 3
reference reps, and shows exactly one known fault. The moving arm's points are rotated
or shifted rigidly (bone lengths kept), the fault grows with the raise (none with the arm
down, full at the top), and every measurement is then recomputed from the moved points
with the canonical code (exercise_gold.measurements, shared/arm_features). Feature
values are never edited directly. Reps whose arm or trunk bones change by more than
MAX_BONE_STRETCH are dropped.

Rows come out in exercise gold movement_features shape with label_correct=False plus
label_source="synthetic", synthetic_fault, magnitude, source_recording_id,
source_rep_index and synthetic_version. They are training data or a diagnostic for the
reported cause; never evaluate on them as real reps or use them as references.

    python -m data_pipeline.synthetic_arm --gold data/gold/<run> --silver data/sample-clean-data \
        --output data/synthetic/shoulder-abduction.parquet
"""

import argparse
from collections import defaultdict
import json
import logging
import math
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.exercise_gold import ARM_EXERCISES, gold_provenance, measurements
from data_pipeline.shared.arm_features import ARM_FEATURES, arm_measurements
from data_pipeline.synthetic import _positions, _rotate, _with_positions

LOGGER = logging.getLogger("movemint.synthetic_arm")
SYNTHETIC_VERSION = "synth_arm_v1"
EXERCISE_ID = "shoulder_abduction"
# Uniform magnitude ranges. Degrees except shrug (torso lengths). too_low and trunk_lean are
# sized from the real UI-PRMD m07 incorrect reps (about 26 degrees lower, leaning up to about
# 17 degrees); elbow_bent starts above Kinect's straight-elbow noise (reads about 160 degrees).
FAULT_RANGES = {
    "too_low": (20.0, 45.0),
    "elbow_bent": (25.0, 50.0),
    "arm_forward": (25.0, 45.0),
    "shrug": (0.05, 0.10),
    "trunk_lean": (5.0, 15.0),
}
FAULTS = tuple(FAULT_RANGES)
REFERENCE_REPS = 3
MAX_BONE_STRETCH = 0.05
DOWN = np.array((0.0, 1.0, 0.0))
UP = -DOWN
# shoulder, elbow, wrist, then hand points MediaPipe may also give
ARMS = {"left": (11, 13, 15, [17, 19, 21]), "right": (12, 14, 16, [18, 20, 22])}
UPPER_BODY = list(range(23))


def _unit(v):
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(n > 1e-8, v / n, np.nan)


def raise_weight(p, side):
    """Per-frame 0..1: how far the arm is through the raise (0 = lowest, 1 = highest)."""
    shoulder, elbow, _, _ = ARMS[side]
    arm = _unit(p[:, elbow] - p[:, shoulder])
    elevation = np.degrees(np.arccos(np.clip(arm @ DOWN, -1, 1)))
    low, high = np.nanmin(elevation), np.nanmax(elevation)
    if not np.isfinite([low, high]).all() or high - low < 1e-6:
        return np.zeros(len(p))
    return np.nan_to_num(np.clip((elevation - low) / (high - low), 0, 1))


def _axes(frame):
    lateral = frame[24] - frame[23]
    lateral = lateral - (lateral @ UP) * UP
    lateral = lateral / np.linalg.norm(lateral)
    return lateral, np.cross(UP, lateral)  # towards the right hip; the way the person faces


def perturb_arm(frames, side, fault, magnitude):
    """Frames showing one arm fault; the input is not modified."""
    if fault not in FAULT_RANGES:
        raise ValueError(f"unknown fault {fault!r}")
    p = _positions(frames)
    q = p.copy()
    shoulder, elbow, wrist, hand = ARMS[side]
    below_shoulder = [elbow, wrist, *hand]
    below_elbow = [wrist, *hand]
    weight = raise_weight(p, side)
    torso = np.nanmedian(np.linalg.norm(p[:, [11, 12]].mean(axis=1) - p[:, [23, 24]].mean(axis=1), axis=1))
    for i in range(len(p)):
        w = weight[i]
        if w <= 0 or not np.isfinite(p[i, [shoulder, elbow, wrist, 23, 24]]).all():
            continue
        lateral, forward = _axes(p[i])
        outward = lateral if side == "right" else -lateral
        if fault == "too_low":
            arm = p[i, elbow] - p[i, shoulder]
            axis = np.cross(arm, DOWN)  # turning about it brings the arm towards straight down
            if np.linalg.norm(axis) > 1e-6:
                q[i, below_shoulder] = _rotate(p[i, below_shoulder], axis, math.radians(magnitude * w), p[i, shoulder])
        elif fault == "elbow_bent":
            forearm = p[i, wrist] - p[i, elbow]
            axis = np.cross(forearm, forward)  # bends the forearm forwards
            if np.linalg.norm(axis) > 1e-6:
                q[i, below_elbow] = _rotate(p[i, below_elbow], axis, math.radians(magnitude * w), p[i, elbow])
        elif fault == "arm_forward":
            turned = [_rotate(p[i, below_shoulder], UP, sign * math.radians(magnitude * w), p[i, shoulder])
                      for sign in (1.0, -1.0)]
            q[i, below_shoulder] = max(turned, key=lambda pts: (pts[0] - p[i, shoulder]) @ forward)
        elif fault == "shrug":
            q[i, [shoulder, *below_shoulder]] = p[i, [shoulder, *below_shoulder]] + magnitude * w * torso * UP
        elif fault == "trunk_lean":
            # lean away from the raised arm, about the hips
            centre = p[i, [23, 24]].mean(axis=0)
            tilted = [_rotate(p[i, UPPER_BODY], forward, sign * math.radians(magnitude * w), centre)
                      for sign in (1.0, -1.0)]
            q[i, UPPER_BODY] = min(tilted, key=lambda pts: (pts[[11, 12]].mean(axis=0) - centre) @ outward)
    return _with_positions(frames, q)


def max_stretch(before, after, side, *, trunk=True):
    """Largest relative change in the moving arm's two bones (and the trunk, unless shrugging)."""
    p, q = _positions(before), _positions(after)
    shoulder, elbow, wrist, _ = ARMS[side]

    def lengths(x):
        bones = [np.linalg.norm(x[:, shoulder] - x[:, elbow], axis=1),
                 np.linalg.norm(x[:, elbow] - x[:, wrist], axis=1)]
        if trunk:
            bones.append(np.linalg.norm(x[:, [11, 12]].mean(axis=1) - x[:, [23, 24]].mean(axis=1), axis=1))
        return np.array(bones)

    old, new = lengths(p), lengths(q)
    with np.errstate(invalid="ignore", divide="ignore"):
        change = np.abs(new - old) / old
    return float(np.nanmax(change)) if np.isfinite(change).any() else 0.0


def select_sources(rows, splits=None, *, roles=("train_pool",)):
    """Correct, usable shoulder-abduction reps after each person's first REFERENCE_REPS correct reps."""
    # Splits are per (person, exercise): only this exercise's roles count.
    allowed = None if splits is None else {s["participant_id"] for s in splits if s["split_role"] in roles
                                           and s.get("exercise_id", EXERCISE_ID) == EXERCISE_ID}
    by_person = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r["participant_id"], r["recording_id"], r["rep_index"] or 0)):
        if r["exercise_id"] in ARM_EXERCISES and r["label_correct"] is True and r["is_usable"]:
            by_person[r["participant_id"]].append(r)
    return [r for person, reps in by_person.items() if allowed is None or person in allowed
            for r in reps[REFERENCE_REPS:]]


def synthesize(row, window, fault, magnitude):
    """One synthetic gold row from a source row and its frames, or None if bones stretch."""
    side = row["arm_moving_side"]
    moved = perturb_arm(window, side, fault, magnitude)
    if max_stretch(window, moved, side, trunk=fault != "shrug") > MAX_BONE_STRETCH:
        return None
    values, fraction, reason = measurements(moved, row.get("exercise_id", EXERCISE_ID))
    arm, new_side, _ = arm_measurements(moved)
    if new_side != side:
        return None  # the fault made the other arm look like the moving one
    return {**row, **values, **arm, "arm_moving_side": side, "valid_frame_fraction": fraction,
            "is_usable": reason is None, "exclusion_reason": reason,
            "recording_id": f"{row['recording_id']}#synthetic:{fault}:{magnitude:.3f}",
            "label_correct": False, "label_source": "synthetic", "synthetic_fault": fault,
            "magnitude": float(magnitude), "source_recording_id": row["recording_id"],
            "source_rep_index": row["rep_index"], "synthetic_version": SYNTHETIC_VERSION}


def load_windows(silver_base, sources):
    """Frames of each source rep, by (recording_id, rep_index), from every silver folder."""
    wanted = {r["recording_id"]: r for r in sources}
    frames = defaultdict(list)
    for folder in sorted(Path(silver_base).iterdir()):
        path = folder / "pose_frames.parquet"
        if not path.exists():
            continue
        table = pq.read_table(path, filters=[("recording_id", "in", sorted(wanted))])
        for f in table.to_pylist():
            frames[f["recording_id"]].append(f)
    out = {}
    for rid, row in wanted.items():
        window = [f for f in sorted(frames[rid], key=lambda f: f["frame_index"])
                  if row["start_frame"] <= f["frame_index"] < row["end_frame"]]
        if window:
            out[(rid, row["rep_index"])] = window
    return out


def generate(sources, windows, *, seed=490, per_fault=2, faults=FAULTS):
    rng = np.random.default_rng(seed)
    rows, dropped = [], 0
    for row in sources:
        window = windows.get((row["recording_id"], row["rep_index"]))
        if not window:
            continue
        for fault in faults:
            low, high = FAULT_RANGES[fault]
            for _ in range(per_fault):
                made = synthesize(row, window, fault, float(rng.uniform(low, high)))
                if made is None:
                    dropped += 1
                else:
                    rows.append(made)
    LOGGER.info("%d synthetic reps from %d sources (%d dropped)", len(rows), len(sources), dropped)
    return rows


def provenance_metadata(gold_dir, roles):
    """Parquet metadata naming the gold run (and its checksums) and the split roles the reps came from."""
    return {b"gold_provenance": json.dumps(gold_provenance(gold_dir), sort_keys=True).encode(),
            b"source_roles": json.dumps(sorted(roles)).encode()}


def run(gold_dir, silver_base, output, *, seed=490, per_fault=2, faults=FAULTS, roles=("train_pool",)):
    gold_dir = Path(gold_dir)
    rows = pq.read_table(gold_dir / "movement_features.parquet").to_pylist()
    splits_path = gold_dir / "participant_splits.parquet"
    splits = pq.read_table(splits_path).to_pylist() if splits_path.exists() else None
    sources = select_sources(rows, splits, roles=roles)
    synthetic = generate(sources, load_windows(silver_base, sources), seed=seed, per_fault=per_fault, faults=faults)
    if not synthetic:
        raise ValueError("No synthetic reps were made")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(synthetic)
    pq.write_table(table.replace_schema_metadata({b"synthetic_version": SYNTHETIC_VERSION.encode(),
                                                  b"seed": str(seed).encode(),
                                                  **provenance_metadata(gold_dir, roles)}), output)
    return output, len(sources), len(synthetic)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gold", required=True, help="Exercise gold folder (movement_features.parquet)")
    parser.add_argument("--silver", required=True, help="Base folder holding the silver dataset folders")
    parser.add_argument("--output", required=True)
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--per-fault", type=int, default=2)
    parser.add_argument("--faults", nargs="+", choices=FAULTS, default=list(FAULTS))
    parser.add_argument("--roles", nargs="+", default=["train_pool"])
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    path, n_sources, n = run(args.gold, args.silver, args.output, seed=args.seed, per_fault=args.per_fault,
                             faults=tuple(args.faults), roles=tuple(args.roles))
    print(f"{n} synthetic reps from {n_sources} source reps -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
