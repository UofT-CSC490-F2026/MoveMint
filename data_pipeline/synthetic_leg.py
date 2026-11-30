"""Make side-leg-abduction faults by moving joints, then recomputing measurements.

Matches synthetic_arm: correct non-reference source reps, one fault per copy,
smooth raise-dependent perturbations, preserved bones and explicit provenance.
"""

import argparse
from collections import defaultdict
from pathlib import Path
import math

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .exercise_gold import measurements
from .shared.arm_features import _angle
from .shared.leg_features import DOWN, UP, LEG_FEATURES, LEGS, body_axes, leg_measurements
from .synthetic import _positions, _rotate, _with_positions
from .synthetic_arm import provenance_metadata


EXERCISE_ID = "side_leg_raise"
SYNTHETIC_VERSION = "synth_side_leg_v1"
REFERENCE_REPS = 3
MAX_BONE_STRETCH = 0.05
# Fixed augmentation ranges, not clinical cutoffs or fitted to held-out labels.
FAULT_RANGES = {"too_low": (10.0, 20.0), "knee_bent": (20.0, 40.0),
                "leg_forward": (20.0, 40.0), "hip_hike": (0.04, 0.08), "trunk_lean": (5.0, 15.0)}
FAULTS = tuple(FAULT_RANGES)
FAULT_FEATURES = {"too_low": ("leg_peak_abduction_deg", -1), "knee_bent": ("leg_knee_min_deg", -1),
                  "leg_forward": ("leg_forward_deg", 1), "hip_hike": ("leg_hip_hike_norm", 1),
                  "trunk_lean": ("leg_trunk_side_lean_deg", 1)}
FOOT = {"left": (27, 29, 31), "right": (28, 30, 32)}


def perturb_leg(frames, side, fault, magnitude):
    if fault not in FAULT_RANGES:
        raise ValueError(f"Unknown leg fault: {fault}")
    p = _positions(frames)
    q = p.copy()
    hip, knee, ankle, support = LEGS[side]
    lower = [knee, *FOOT[side]]
    elevations = np.array([_angle(v, DOWN) if np.isfinite(v).all() else np.nan
                           for v in p[:, knee] - p[:, hip]], dtype=float)
    if not np.isfinite(elevations).any():
        return _with_positions(frames, q)
    low, high = np.nanmin(elevations), np.nanmax(elevations)
    weight = np.nan_to_num(np.clip((elevations - low) / max(high - low, 1e-8), 0, 1))
    for i, frame in enumerate(p):
        w = weight[i]
        if w <= 0 or not np.isfinite(frame[[11, 12, 23, 24, knee, ankle]]).all():
            continue
        axes = body_axes(frame)
        if axes is None:
            continue
        lateral, forward = axes
        if fault == "too_low":
            axis = np.cross(frame[knee] - frame[hip], DOWN)
            if np.linalg.norm(axis) > 1e-8:
                degrees = min(magnitude * w, max(0, elevations[i] - 1))
                q[i, lower] = _rotate(frame[lower], axis, math.radians(degrees), frame[hip])
        elif fault == "knee_bent":
            axis = np.cross(frame[ankle] - frame[knee], -forward)
            if np.linalg.norm(axis) > 1e-8:
                q[i, FOOT[side]] = _rotate(frame[list(FOOT[side])], axis, math.radians(magnitude * w), frame[knee])
        elif fault == "leg_forward":
            candidates = [_rotate(frame[lower], UP, sign * math.radians(magnitude * w), frame[hip]) for sign in (1, -1)]
            q[i, lower] = max(candidates, key=lambda moved: np.dot(moved[0] - frame[hip], forward))
        elif fault == "hip_hike":
            torso = np.linalg.norm((frame[11] + frame[12] - frame[23] - frame[24]) / 2)
            width = np.linalg.norm(frame[hip] - frame[support])
            if width > 1e-8:
                radians = min(0.35, magnitude * w * torso / width)
                joints = [hip, *lower]
                candidates = [_rotate(frame[joints], forward, sign * radians, frame[support]) for sign in (1, -1)]
                q[i, joints] = max(candidates, key=lambda moved: np.dot(moved[0] - frame[support], UP))
        elif fault == "trunk_lean":
            centre = (frame[23] + frame[24]) / 2
            outward = lateral * (1 if side == "right" else -1)
            candidates = [_rotate(frame[:23], forward, sign * math.radians(magnitude * w), centre) for sign in (1, -1)]
            q[i, :23] = min(candidates, key=lambda moved: np.dot((moved[11] + moved[12]) / 2 - centre, outward))
        # Hip hike moves the pelvis: keep every generated frame hip-centred.
        q[i] -= (q[i, 23] + q[i, 24]) / 2
    return _with_positions(frames, q)


def max_stretch(before, after, side, *, trunk=True):
    p, q = _positions(before), _positions(after)
    pairs = [(23, 24), (11, 12), (23, 25), (25, 27), (24, 26), (26, 28)]
    old = [np.linalg.norm(p[:, a] - p[:, b], axis=1) for a, b in pairs]
    new = [np.linalg.norm(q[:, a] - q[:, b], axis=1) for a, b in pairs]
    if trunk:
        old.append(np.linalg.norm((p[:, 11] + p[:, 12] - p[:, 23] - p[:, 24]) / 2, axis=1))
        new.append(np.linalg.norm((q[:, 11] + q[:, 12] - q[:, 23] - q[:, 24]) / 2, axis=1))
    old, new = np.array(old), np.array(new)
    valid = np.isfinite(old) & np.isfinite(new) & (old > 1e-8)
    return float(np.max(np.abs(new[valid] - old[valid]) / old[valid])) if valid.any() else math.inf


def select_sources(rows, splits=None, *, roles=("train_pool",)):
    # Splits are per (person, exercise): only this exercise's roles count.
    allowed = None if splits is None else {r["participant_id"] for r in splits if r["split_role"] in roles
                                           and r.get("exercise_id", EXERCISE_ID) == EXERCISE_ID}
    by_person = defaultdict(list)
    for row in sorted(rows, key=lambda r: (r["participant_id"], r["recording_id"], r["rep_index"])):
        if row["exercise_id"] == EXERCISE_ID and row["label_correct"] is True and row["is_usable"]:
            by_person[row["participant_id"]].append(row)
    return [r for pid, rows in by_person.items() if allowed is None or pid in allowed for r in rows[REFERENCE_REPS:]]


def load_windows(silver, sources):
    # REHAB24 has multiple repetitions per recording: never collapse to one row per ID.
    wanted = defaultdict(list)
    for row in sources:
        wanted[row["recording_id"]].append(row)
    if not wanted:
        return {}
    frames = defaultdict(list)
    for folder in sorted(Path(silver).iterdir()):
        path = folder / "pose_frames.parquet"
        if path.exists():
            for frame in pq.read_table(path, filters=[("recording_id", "in", sorted(wanted))]).to_pylist():
                frames[frame["recording_id"]].append(frame)
    return {(rid, row["rep_index"]): sorted([f for f in frames[rid] if row["start_frame"] <= f["frame_index"] < row["end_frame"]],
                                           key=lambda f: f["frame_index"])
            for rid, rows in wanted.items() for row in rows}


def matches_fault(source, made, fault, magnitude):
    """A source's existing pose can make a rotation reduce a fault: reject those copies."""
    column, sign = FAULT_FEATURES[fault]
    before, after = source.get(column), made.get(column)
    return (before is not None and after is not None and math.isfinite(before) and math.isfinite(after)
            and sign * (after - before) >= max(1e-6, .1 * magnitude))


def synthesize(row, window, fault, magnitude):
    side = row["leg_moving_side"]
    moved = perturb_leg(window, side, fault, magnitude)
    if max_stretch(window, moved, side, trunk=fault != "hip_hike") > MAX_BONE_STRETCH:
        return None
    values, fraction, reason = measurements(moved, EXERCISE_ID)
    leg, new_side, coverage = leg_measurements(moved)
    if (new_side != side or any(v is None or not math.isfinite(v) for v in leg.values())
            or not matches_fault(row, leg, fault, magnitude)):
        return None
    return {**row, **values, **leg, "leg_moving_side": side, "valid_frame_fraction": min(fraction, coverage),
            "is_usable": reason is None, "exclusion_reason": reason,
            "recording_id": f"{row['recording_id']}#synthetic:{fault}:{magnitude:.3f}", "label_correct": False,
            "label_source": "synthetic", "synthetic_fault": fault, "magnitude": float(magnitude),
            "source_recording_id": row["recording_id"], "source_rep_index": row["rep_index"],
            "synthetic_version": SYNTHETIC_VERSION}


def run(gold, silver, output, *, seed=490, per_fault=2, roles=("train_pool",)):
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    rows = pq.read_table(Path(gold) / "movement_features.parquet").to_pylist()
    splits = pq.read_table(Path(gold) / "participant_splits.parquet").to_pylist()
    sources = select_sources(rows, splits, roles=roles)
    windows = load_windows(silver, sources)
    rng = np.random.default_rng(seed)
    made = []
    for row in sources:
        for fault, (low, high) in FAULT_RANGES.items():
            for _ in range(per_fault):
                result = synthesize(row, windows[(row["recording_id"], row["rep_index"])], fault, float(rng.uniform(low, high)))
                if result is not None:
                    made.append(result)
    if not made:
        raise ValueError("No synthetic leg repetitions were made")
    output.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(made).replace_schema_metadata({b"synthetic_version": SYNTHETIC_VERSION.encode(), b"seed": str(seed).encode(),
                                                              b"fault_validation": b"named feature worsens by at least 10 percent of the sampled magnitude",
                                                              **provenance_metadata(gold, roles)})
    pq.write_table(table, output, compression="zstd")
    return output, len(sources), len(made)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("gold", "silver", "output"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--per-fault", type=int, default=2)
    parser.add_argument("--roles", nargs="+", default=["train_pool"])
    args = parser.parse_args(argv)
    path, sources, count = run(args.gold, args.silver, args.output, seed=args.seed, per_fault=args.per_fault, roles=tuple(args.roles))
    print(f"{count} synthetic leg reps from {sources} source reps -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
