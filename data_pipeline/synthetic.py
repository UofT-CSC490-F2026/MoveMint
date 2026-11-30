"""Synthetic faulty sit-to-stand reps made by perturbing correct reps.

Each synthetic rep starts from one real, correct, non-calibration rep and shows exactly
one known fault. Two methods:

- landmarks (default, synth_v2): the rep's 3D body points are moved with rigid
  rotations and translations, so bone lengths are kept, and every measurement is then
  recomputed from the moved points with the canonical code: the gold form features
  (rep_signals + features_from_signals) and the 27 movement features
  (compute_movement_features). Use this for the 32-feature model.
- signals (synth_v1): the smoothed knee, hip, trunk-lean, height and asymmetry signals
  are changed and only the gold form features are recomputed; movement features stay
  NULL.

Feature values are never edited directly (A2 build guide, Step 12; tag a2-final).

Rows come out in gold rep_features shape with the person-relative features left NULL:
consumers rebuild them from the person's real calibration reps with build_baselines /
apply_baselines. Extra columns: label_source="synthetic", synthetic_fault, magnitude,
source_rep_id, source_recording_id, source_rep_index, synthetic_version.

Synthetic reps are training data or a diagnostic for joint flags. They must never be
scored as real evaluation reps, and never be used as calibration.

    python -m data_pipeline.synthetic --output data/synthetic/synth.parquet
"""

import argparse
from collections import defaultdict
import json
import logging
from pathlib import Path
import warnings

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.shared.config import PROJECT_ROOT as ROOT
from data_pipeline.shared.features import (
    N_CALIBRATION_REPS, UP, angle, features_from_signals, rep_signals,
)
from data_pipeline.shared.movement_features import FEATURES as MOVEMENT_FEATURES, compute_movement_features


LOGGER = logging.getLogger("movemint.augment")
SYNTHETIC_VERSION = "synth_v1"
METHOD_VERSIONS = {"signals": SYNTHETIC_VERSION, "landmarks": "synth_v3"}
METHODS = tuple(METHOD_VERSIONS)
# MediaPipe joints: 0-22 are the head, shoulders, arms and hands; legs are hip, knee, ankle.
UPPER_BODY = list(range(23))
HIPS = [23, 24]
LEGS = {"left": (23, 25, 27), "right": (24, 26, 28)}
LEG_POINTS = {"left": [25, 27, 29, 31], "right": [26, 28, 30, 32]}  # knee, ankle, heel, toe
ARM_POINTS = {"left": (11, [13, 15, 17, 19, 21]), "right": (12, [14, 16, 18, 20, 22])}  # shoulder, rest
# Magnitude ranges from the A2 build guide, Step 12. Units: knee/hip excursion kept (fraction),
# time kept (fraction), degrees added at the deepest bend.
FAULT_RANGES = {
    "too_shallow": (0.55, 0.80),
    "too_fast": (0.40, 0.65),
    "trunk_lean": (15.0, 30.0),
    "asymmetry": (10.0, 20.0),
    # Landmark-only faults, compared with the person's reference reps:
    "stance_wide": (0.5, 1.0),     # hip widths added between the ankles
    "stance_narrow": (0.4, 0.7),   # fraction of the stance width removed
    "arm_position": (60.0, 120.0),  # degrees both arms rotate about the shoulders
}
FAULTS = tuple(FAULT_RANGES)
LANDMARK_FAULTS = tuple(f for f in FAULTS if f != "too_fast")
# What the default 5-feature model can see; stance and arm faults need form_stance_arm.
DEFAULT_LANDMARK_FAULTS = ("too_shallow", "trunk_lean", "asymmetry")
SIGNAL_FAULTS = ("too_shallow", "too_fast", "trunk_lean", "asymmetry")
STANCE_ARM_FAULTS = ("stance_wide", "stance_narrow", "arm_position")
# The train-pool file the kinecal-v4 recipe fits (form-analysis-model/data/synthetic-train-pool.parquet).
TRAIN_POOL_DEFAULTS = {"faults": [*DEFAULT_LANDMARK_FAULTS, *STANCE_ARM_FAULTS], "per_fault": 2, "seed": 490}
# Variants alternate by copy: which leg is straighter, or which way the arms move.
VARIANTS = {"asymmetry": ("left", "right"), "arm_position": ("forward", "outward")}
MIN_STANCE_WIDTH = 0.35  # hip widths: narrower feet would overlap
MIN_NARROWABLE_WIDTH = 0.8
RELATIVE_FEATURES = (
    "knee_rom_ratio_to_baseline", "rep_duration_ratio_to_baseline", "knee_rom_pct_of_person_max",
    "trunk_lean_delta_deg", "knee_asymmetry_delta_deg",
)
KEYS = ["recording_id", "rep_index"]
FRAME_COLUMNS = ["recording_id", "frame_index", "timestamp_ms", "pose_detected", "world_landmarks"]


def bend_weight(signals, t):
    """0 at full extension, 1 at the deepest knee bend, sampled at times t."""
    tk, knee, _ = signals["knee"]
    if len(knee) < 2 or knee.max() - knee.min() <= 0:
        return np.zeros(len(t))
    bend = (knee.max() - np.interp(t, tk, knee)) / (knee.max() - knee.min())
    return np.clip(bend, 0.0, 1.0)


def perturb_signals(signals, fault, magnitude):
    """(new signals, duration scale) showing one fault; the input is not modified."""
    if fault not in SIGNAL_FAULTS:
        raise ValueError(f"unknown fault {fault!r}")
    out = {name: (t.copy(), y.copy(), resampled) for name, (t, y, resampled) in signals.items()}
    scale = 1.0

    def shrink_toward_max(name, keep):
        t, y, resampled = out[name]
        if len(y):
            out[name] = (t, y.max() - (y.max() - y) * keep, resampled)

    if fault == "too_shallow":
        # Less bend: knee and hip excursion and pelvis travel shrink toward standing.
        for name in ("knee", "hip", "height"):
            shrink_toward_max(name, magnitude)
    elif fault == "too_fast":
        # Same movement in less time; every signal shares the rep's start time.
        starts = [t[0] for t, y, _ in out.values() if len(t)]
        if starts:
            t0 = min(starts)
            out = {name: (t0 + (t - t0) * magnitude, y, r) for name, (t, y, r) in out.items()}
        scale = magnitude
    elif fault == "trunk_lean":
        # Chest tips forward most at the deepest bend; the shoulder-hip-knee angle closes with it.
        t, lean, resampled = out["lean"]
        out["lean"] = (t, lean + magnitude * bend_weight(signals, t), resampled)
        t, hip, resampled = out["hip"]
        out["hip"] = (t, hip - magnitude * bend_weight(signals, t), resampled)
    elif fault == "asymmetry":
        # One knee bends `magnitude` degrees less at the bottom; the two-leg mean moves by half.
        if "asymmetry" not in out:
            raise ValueError("asymmetry needs a two-leg rep")
        t, asym, resampled = out["asymmetry"]
        out["asymmetry"] = (t, asym + magnitude * bend_weight(signals, t), resampled)
        t, knee, resampled = out["knee"]
        out["knee"] = (t, knee + magnitude / 2 * bend_weight(signals, t), resampled)
    return out, scale


def _positions(frames):
    """(n_frames, 33, 3) world positions of every listed landmark; NaN when absent."""
    p = np.full((len(frames), 33, 3), np.nan)
    for i, frame in enumerate(frames):
        for landmark in frame.get("world_landmarks") or ():
            p[i, landmark["joint_id"]] = [np.nan if landmark[c] is None else landmark[c] for c in "xyz"]
    return p


def _with_positions(frames, p):
    """Copies of frames with landmark coordinates replaced; visibility is kept."""
    out = []
    for i, frame in enumerate(frames):
        landmarks = []
        for landmark in frame.get("world_landmarks") or ():
            x, y, z = p[i, landmark["joint_id"]]
            moved = np.isfinite([x, y, z]).all()
            landmarks.append({**landmark, **({"x": float(x), "y": float(y), "z": float(z)} if moved else {})})
        out.append({**frame, "world_landmarks": landmarks})
    return out


def _rotate(points, axis, radians, center):
    """Rotate points (..., 3) by radians about a unit axis through center (Rodrigues)."""
    v = points - center
    k = axis / np.linalg.norm(axis)
    along = (v @ k)[..., None] * k
    return center + v * np.cos(radians) + np.cross(k, v) * np.sin(radians) + along * (1 - np.cos(radians))


def _open_knee(frame, leg, degrees_):
    """Hip position after rotating the thigh about the knee so the knee opens by degrees_."""
    hip, knee, ankle = (frame[j] for j in LEGS[leg])
    if not np.isfinite([hip, knee, ankle]).all() or degrees_ <= 0:
        return None if not np.isfinite([hip, knee, ankle]).all() else hip
    normal = np.cross(hip - knee, ankle - knee)
    if np.linalg.norm(normal) < 1e-9:
        return hip  # leg already straight
    before = angle(hip[None], knee[None], ankle[None])[0]
    for sign in (1.0, -1.0):  # the plane normal's orientation decides which way opens the knee
        moved = _rotate(hip, normal, sign * np.radians(degrees_), knee)
        if angle(moved[None], knee[None], ankle[None])[0] > before:
            return moved
    return hip


def _horizontal_unit(v):
    v = v - (v @ UP) * UP
    size = np.linalg.norm(v)
    return v / size if np.isfinite(size) and size > 1e-3 else None


def _forward(p, frame_index):
    """Horizontal unit vector the person faces.

    Bent knees point forward of the hips, so use hips -> knees at the deepest bend,
    then toes -> heels, then the movement features' convention (UP x hip line).
    """
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        knees = np.nanmean(p[frame_index, [25, 26]], axis=0) - np.nanmean(p[frame_index, HIPS], axis=0)
        feet = np.nanmean(p[:, [31, 32]] - p[:, [29, 30]], axis=(0, 1))
        lateral = np.nanmean(p[:, 24] - p[:, 23], axis=0)
    for candidate in (knees, feet):
        direction = _horizontal_unit(candidate)
        if direction is not None:
            return direction
    side = _horizontal_unit(lateral)
    return None if side is None else _horizontal_unit(np.cross(UP, side))


def _unit(v):
    return v / np.linalg.norm(v)


def _move_feet(p, magnitude, fault, forward):
    """Positions with each leg rotated about its hip so the ankles end up wider or narrower.

    The rotation axis points forward through the hip, so knee bend and bone lengths are
    unchanged and each ankle moves sideways by the same amount in every frame (feet stay
    planted, just somewhere else). Returns None when the rep cannot be moved this way.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        right = _horizontal_unit(np.nanmedian(p[:, 24] - p[:, 23], axis=0))
        hip_width = np.nanmedian(np.linalg.norm(p[:, 24] - p[:, 23], axis=1))
        width = np.nanmedian(np.abs((p[:, 28] - p[:, 27]) @ right)) if right is not None else np.nan
    if right is None or not np.isfinite([hip_width, width]).all() or hip_width <= 0:
        return None
    forward = _unit(forward - (forward @ right) * right)
    if fault == "stance_wide":
        change = magnitude * hip_width
    else:
        if width < MIN_NARROWABLE_WIDTH * hip_width:
            return None
        change = max(MIN_STANCE_WIDTH * hip_width, width * (1 - magnitude)) - width
    down = -UP
    q = p.copy()
    for leg, outward in (("left", -right), ("right", right)):
        hip = p[:, LEGS[leg][0]]
        ankle = p[:, LEGS[leg][2]]
        v = ankle - hip
        lateral, below = v @ outward, v @ down
        radius = np.hypot(lateral, below)
        target = lateral + change / 2
        with np.errstate(invalid="ignore"):
            theta = np.arcsin(np.clip(target / radius, -1, 1)) - np.arctan2(lateral, below)
        for j in LEG_POINTS[leg]:
            w = p[:, j] - hip
            a, b, c = w @ outward, w @ down, w @ forward
            a2 = a * np.cos(theta) + b * np.sin(theta)
            b2 = b * np.cos(theta) - a * np.sin(theta)
            moved = hip + a2[:, None] * outward + b2[:, None] * down + c[:, None] * forward
            ok = np.isfinite(moved).all(axis=1)
            q[ok, j] = moved[ok]
    return q


def _move_arms(p, magnitude, variant):
    """Positions with both arms rotated rigidly about the shoulders, in the trunk's frame.

    forward swings the arms forward and up; outward lifts them out to the sides. The
    elbow bend and the hand shape are kept, and the turn is the same in every frame.
    """
    trunk_up = p[:, [11, 12]].mean(axis=1) - p[:, HIPS].mean(axis=1)
    trunk_up /= np.linalg.norm(trunk_up, axis=1)[:, None]
    lateral = p[:, 12] - p[:, 11]
    lateral -= np.sum(lateral * trunk_up, axis=1)[:, None] * trunk_up
    lateral /= np.linalg.norm(lateral, axis=1)[:, None]
    forward = np.cross(trunk_up, lateral)
    q = p.copy()
    for side, (shoulder, points) in ARM_POINTS.items():
        outward = -lateral if side == "left" else lateral
        axis, towards = (lateral, forward) if variant == "forward" else (forward, outward)
        best = None
        for sign in (1.0, -1.0):  # pick the turn that moves the wrist forward / outward
            moved = np.full_like(p[:, points], np.nan)
            for i in range(len(p)):
                if np.isfinite(axis[i]).all() and np.isfinite(p[i, shoulder]).all():
                    moved[i] = _rotate(p[i, points], axis[i], sign * np.radians(magnitude), p[i, shoulder])
            wrist = points[1]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                gain = np.nanmean(np.sum((moved[:, 1] - p[:, wrist]) * towards, axis=1))
            if best is None or (np.isfinite(gain) and gain > best[0]):
                best = (gain if np.isfinite(gain) else -np.inf, moved)
        ok = np.isfinite(best[1]).all(axis=2)
        target = q[:, points]
        target[ok] = best[1][ok]
        q[:, points] = target
    return q


def perturb_frames(frames, signals, fault, magnitude, *, side="left"):
    """Frames showing one fault, made by rigidly moving body points; the input is not modified.

    trunk_lean: the upper body tips forward about the hip midpoint by magnitude degrees,
      scaled by how bent the knees are (most at the deepest bend).
    too_shallow: at each frame both thighs rotate about the knees so the knee bend is
      magnitude (a fraction) of the original; the hips and upper body move with them.
    asymmetry: one leg's knee bends magnitude degrees less at the deepest bend; the
      pelvis keeps its width and the upper body follows the hip midpoint.
    For these three, feet, knees and shanks stay where they were.
    stance_wide / stance_narrow: each leg rotates about its hip so the ankles are
      magnitude hip widths further apart / a magnitude fraction closer together.
    arm_position: both arms rotate magnitude degrees about the shoulders; side is
      "forward" or "outward".
    """
    if fault not in LANDMARK_FAULTS:
        raise ValueError(f"{fault!r} has no landmark perturbation")
    p = _positions(frames)
    if fault == "arm_position":
        if side not in VARIANTS["arm_position"]:
            raise ValueError(f"arm_position direction must be one of {VARIANTS['arm_position']}")
        return _with_positions(frames, _move_arms(p, magnitude, side))
    t = np.array([frame["timestamp_ms"] for frame in frames], dtype=float) / 1000.0
    weight = bend_weight(signals, t)
    tk, knee, _ = signals["knee"]
    bend = (knee.max() - np.interp(t, tk, knee)) if len(knee) else np.zeros(len(t))
    q = p.copy()
    if fault in ("stance_wide", "stance_narrow"):
        forward = _forward(p, int(np.argmax(weight)))
        moved = None if forward is None else _move_feet(p, magnitude, fault, forward)
        if moved is None:
            raise ValueError("cannot move the feet of this rep")
        return _with_positions(frames, moved)
    if fault == "trunk_lean":
        forward = _forward(p, int(np.argmax(weight)))
        if forward is None:
            raise ValueError("cannot tell which way the person faces")
        axis = np.cross(UP, forward)  # rotating UP about this axis tips it toward forward
        for i in range(len(frames)):
            center = np.mean(p[i, HIPS], axis=0)
            if np.isfinite(center).all():
                q[i, UPPER_BODY] = _rotate(p[i, UPPER_BODY], axis, np.radians(magnitude * weight[i]), center)
        return _with_positions(frames, q)
    for i in range(len(frames)):
        frame = p[i]
        openings = ({leg: (1.0 - magnitude) * bend[i] for leg in LEGS} if fault == "too_shallow"
                    else {side: magnitude * weight[i]})
        hips = {leg: frame[LEGS[leg][0]] for leg in LEGS}
        moved = {leg: hips[leg] if leg not in openings else _open_knee(frame, leg, openings[leg]) for leg in LEGS}
        visible = [leg for leg in LEGS if moved[leg] is not None and np.isfinite(moved[leg]).all()]
        if not visible or (fault == "asymmetry" and len(visible) < 2):
            continue
        if len(visible) == 1:  # one visible leg (side view): the whole body follows its hip
            shift = moved[visible[0]] - hips[visible[0]]
            q[i, UPPER_BODY + HIPS] = frame[UPPER_BODY + HIPS] + shift
            continue
        # Keep the pelvis rigid: same width, centred between the two moved hips.
        middle = (moved["left"] + moved["right"]) / 2
        direction = (moved["left"] - moved["right"]) / np.linalg.norm(moved["left"] - moved["right"])
        half = np.linalg.norm(hips["left"] - hips["right"]) / 2
        q[i, LEGS["left"][0]], q[i, LEGS["right"][0]] = middle + direction * half, middle - direction * half
        q[i, UPPER_BODY] = frame[UPPER_BODY] + (middle - (hips["left"] + hips["right"]) / 2)
    return _with_positions(frames, q)


MAX_BONE_STRETCH = 0.05  # a moved rep may change no thigh, shank, trunk or pelvis length by more


def bone_stretch(before, after):
    """Largest relative change in thigh, shank, trunk or pelvis length over the rep's frames."""
    p, q = _positions(before), _positions(after)
    pairs = [(23, 25), (24, 26), (25, 27), (26, 28), (23, 24)]

    def lengths(x):
        bones = [np.linalg.norm(x[:, a] - x[:, b], axis=1) for a, b in pairs]
        bones.append(np.linalg.norm(x[:, [11, 12]].mean(axis=1) - x[:, HIPS].mean(axis=1), axis=1))
        return np.array(bones)

    old, new = lengths(p), lengths(q)
    with np.errstate(invalid="ignore", divide="ignore"):
        change = np.abs(new - old) / old
    return float(np.nanmax(change)) if np.isfinite(change).any() else 0.0


def synthesize_landmarks(source_row, window, fault, magnitude, copy_index, *, side="left"):
    """One gold-shaped row plus movement features, all measured from perturbed body points.

    Returns None when the source rep's tracking is too inconsistent to move believably
    (some bone would stretch by more than MAX_BONE_STRETCH), for example when the two
    knee angles disagree wildly in a few frames.
    """
    frames, start_ms, end_ms = window
    signals, _, _ = rep_signals(frames)
    try:
        moved = perturb_frames(frames, signals, fault, magnitude, side=side)
    except ValueError:
        if fault in STANCE_ARM_FAULTS:
            return None  # e.g. feet already too close together to narrow
        raise
    if bone_stretch(frames, moved) > MAX_BONE_STRETCH:
        return None
    changed, _, _ = rep_signals(moved)
    row = dict(source_row)
    row.update(features_from_signals(changed, int(source_row["rep_duration_ms"])))
    row.update(compute_movement_features(moved, start_ms, end_ms))
    row.update({name: None for name in RELATIVE_FEATURES})
    source_id = f"{source_row['recording_id']}#{source_row['rep_index']}"
    row.update(
        recording_id=f"synthetic:{fault}:{copy_index}:{source_row['recording_id']}",
        label_correct=False, label_source="synthetic", label_reviewed=False,
        synthetic_fault=fault, magnitude=float(magnitude), source_rep_id=source_id,
        source_recording_id=source_row["recording_id"], source_rep_index=int(source_row["rep_index"]),
        synthetic_version=METHOD_VERSIONS["landmarks"], synthetic_side=side if fault in VARIANTS else None,
    )
    return row


def synthesize(source_row, signals, fault, magnitude, copy_index):
    """One gold-shaped synthetic row from a correct source rep and its signals."""
    changed, scale = perturb_signals(signals, fault, magnitude)
    duration_ms = int(round(source_row["rep_duration_ms"] * scale))
    row = dict(source_row)
    row.update(features_from_signals(changed, duration_ms))
    row.update({name: None for name in RELATIVE_FEATURES})
    source_id = f"{source_row['recording_id']}#{source_row['rep_index']}"
    row.update(
        recording_id=f"synthetic:{fault}:{copy_index}:{source_row['recording_id']}",
        rep_duration_ms=duration_ms,
        label_correct=False, label_source="synthetic", label_reviewed=False,
        synthetic_fault=fault, magnitude=float(magnitude), source_rep_id=source_id,
        source_recording_id=source_row["recording_id"], source_rep_index=int(source_row["rep_index"]),
        synthetic_version=SYNTHETIC_VERSION,
    )
    return row


def ai_participants(rows, manifest):
    """Participants whose videos the curated manifest marks as AI-generated."""
    if manifest is None or not Path(manifest).exists():
        return set()
    sources = json.loads(Path(manifest).read_text(encoding="utf-8"))["sources"]
    videos = [s["video_id"] for s in sources if s.get("ai_generated")]
    hit = rows.recording_id.map(lambda name: any(name.startswith(f"youtube:{v}_") for v in videos))
    return set(rows.loc[hit, "participant_id"])


def select_sources(rows, splits, *, roles=("train_pool",), datasets=None, manifest=None):
    """Correct reps eligible as sources, and the calibration reps they must never be.

    Eligibility mirrors form-analysis-model training: usable, not an AI-generated
    participant, and dataset-labelled, assumed normal (KINECAL) or reviewed. Calibration matches
    form-analysis-model training: each person's first N_CALIBRATION_REPS correct eligible
    reps in (recording_id, rep_index) order, topped up with their earliest other reps when
    fewer are correct. Calibration reps are never perturbed.
    """
    if rows.label_source.eq("synthetic").any():
        raise ValueError("source gold rows must be real reps")
    rows = rows.merge(splits[["participant_id", "source_dataset", "split_role"]],
                      on=["participant_id", "source_dataset"], how="left", validate="many_to_one")
    eligible = rows[rows.is_usable.astype(bool) & ~rows.participant_id.isin(ai_participants(rows, manifest))]
    eligible = eligible[eligible.label_source.isin(["dataset", "assumed_normal"])
                        | eligible.label_reviewed.eq(True)]
    eligible = eligible.assign(_not_correct=~eligible.label_correct.astype(bool))
    eligible = eligible.sort_values(["participant_id", "exercise_id", "_not_correct", *KEYS], kind="stable")
    ordinal = eligible.groupby(["participant_id", "exercise_id"]).cumcount()
    eligible = eligible.drop(columns="_not_correct")
    order = ["participant_id", "exercise_id", *KEYS]
    calibration = eligible[ordinal < N_CALIBRATION_REPS].sort_values(order)
    sources = eligible[(ordinal >= N_CALIBRATION_REPS) & eligible.label_correct.astype(bool)
                       & eligible.split_role.isin(roles)].sort_values(order)
    if datasets:
        sources = sources[sources.source_dataset.isin(datasets)]
    return sources.drop(columns="split_role"), calibration.drop(columns="split_role")


def load_rep_windows(silver_base, keys):
    """{(recording_id, rep_index): (frames, start_ms, end_ms)} for the requested reps."""
    wanted = defaultdict(set)
    for recording_id, rep_index in keys:
        wanted[recording_id].add(rep_index)
    found = {}
    for folder in sorted(Path(silver_base).iterdir()):
        if not (folder / "rep_annotations.parquet").exists():
            continue
        annotations = [a for a in pq.read_table(folder / "rep_annotations.parquet").to_pylist()
                       if a["rep_index"] in wanted.get(a["recording_id"], ())]
        if not annotations:
            continue
        recordings = sorted({a["recording_id"] for a in annotations})
        table = pq.read_table(folder / "pose_frames.parquet", columns=FRAME_COLUMNS,
                              filters=[("recording_id", "in", recordings)])
        frames = defaultdict(list)
        for frame in table.to_pylist():
            frames[frame["recording_id"]].append(frame)
        for items in frames.values():
            items.sort(key=lambda frame: frame["frame_index"])
        for a in annotations:
            window = [f for f in frames[a["recording_id"]] if a["start_frame"] <= f["frame_index"] < a["end_frame"]]
            found[(a["recording_id"], a["rep_index"])] = (window, a["start_ms"], a["end_ms"])
    missing = set(keys) - set(found)
    if missing:
        raise ValueError(f"{len(missing)} source reps have no silver frames, e.g. {sorted(missing)[0]}")
    return found


def load_rep_signals(silver_base, keys):
    """{(recording_id, rep_index): signals} for the requested reps, from silver tables."""
    return {key: rep_signals(frames)[0] for key, (frames, _, _) in load_rep_windows(silver_base, keys).items()}


def generate(sources, signals, *, seed=490, per_fault=2, faults=FAULTS, windows=None):
    """per_fault synthetic reps per fault per source rep, magnitudes drawn uniformly.

    With windows (from load_rep_windows), faults are made by moving body points
    (synth_v2) and movement features are measured too; otherwise signals are changed.
    """
    rng = np.random.default_rng(seed)
    out, skipped = [], defaultdict(int)
    for _, source in sources.sort_values(KEYS).iterrows():
        key = (source.recording_id, source.rep_index)
        rep_signals_ = signals[key]
        for fault in faults:
            low, high = FAULT_RANGES[fault]
            magnitudes = rng.uniform(low, high, size=per_fault)  # drawn even if skipped: stable stream
            if fault == "asymmetry" and "asymmetry" not in rep_signals_:
                continue  # one-leg (side view) reps have no asymmetry signal
            for copy_index, magnitude in enumerate(magnitudes):
                if windows is None:
                    out.append(synthesize(source.to_dict(), rep_signals_, fault, magnitude, copy_index))
                else:
                    variants = VARIANTS.get(fault, ("left",))
                    side = variants[copy_index % len(variants)]
                    row = synthesize_landmarks(source.to_dict(), windows[key], fault, magnitude,
                                               copy_index, side=side)
                    if row is None:
                        skipped[fault] += 1
                    else:
                        out.append(row)
    if any(skipped.values()):
        LOGGER.info("skipped reps whose tracking could not be moved believably: %s", dict(skipped))
    return pd.DataFrame(out)




def run(gold_run, silver_base, output, *, seed=490, per_fault=2, faults=None,
        roles=("train_pool",), datasets=None, manifest=None, method="landmarks"):
    """Write synthetic reps; faults default to every fault the method supports."""
    if faults is None:
        faults = DEFAULT_LANDMARK_FAULTS if method == "landmarks" else SIGNAL_FAULTS
    if Path(output).exists():
        raise ValueError(f"{output}: refusing to overwrite")
    rows = pq.read_table(Path(gold_run) / "rep_features.parquet").to_pandas()
    splits = pq.read_table(Path(gold_run) / "participant_splits.parquet").to_pandas()
    sources, _ = select_sources(rows, splits, roles=roles, datasets=datasets, manifest=manifest)
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    if method == "landmarks" and "too_fast" in faults:
        raise ValueError("too_fast has no landmark perturbation; it only changes duration, "
                         "which the form model does not use")
    if method == "signals" and set(faults) - set(SIGNAL_FAULTS):
        raise ValueError(f"the signals method only supports {SIGNAL_FAULTS}")
    keys = list(zip(sources.recording_id, sources.rep_index))
    windows = load_rep_windows(silver_base, keys)
    signals = {key: rep_signals(frames)[0] for key, (frames, _, _) in windows.items()}
    synthetic = generate(sources, signals, seed=seed, per_fault=per_fault, faults=faults,
                         windows=windows if method == "landmarks" else None)
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    metadata = {"synthetic_version": METHOD_VERSIONS[method], "method": method, "seed": str(seed), "per_fault": str(per_fault),
                "roles": ",".join(roles), "gold_run": Path(gold_run).name,
                "fault_ranges": json.dumps(FAULT_RANGES)}
    table = pa.Table.from_pandas(synthetic, preserve_index=False)
    table = table.replace_schema_metadata({**(table.schema.metadata or {}), **metadata})
    pq.write_table(table, output)
    return sources, synthetic


def summary(sources, synthetic):
    """Median change in raw measurements from each source rep, per fault."""
    columns = ["knee_rom_deg", "hip_rom_deg", "rep_duration_ms", "trunk_lean_max_deg",
               "knee_asymmetry_max_deg", "knee_peak_velocity_norm"]
    base = sources.assign(source_rep_id=sources.recording_id + "#" + sources.rep_index.astype(str))
    merged = synthetic.merge(base[["source_rep_id", *columns]], on="source_rep_id", suffixes=("", "_src"))
    lines = ["| fault | n | " + " | ".join(f"Δ {c}" for c in columns) + " |",
             "|---|---:|" + "---:|" * len(columns)]
    for fault, group in merged.groupby("synthetic_fault"):
        deltas = [np.nanmedian(group[c].astype(float) - group[f"{c}_src"].astype(float)) for c in columns]
        lines.append(f"| {fault} | {len(group)} | " + " | ".join(f"{d:+.2f}" for d in deltas) + " |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    gold = ROOT / "data/gold"
    parser.add_argument("--gold-run", type=Path)
    parser.add_argument("--silver", type=Path, default=ROOT / "data/sample-clean-data")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--per-fault", type=int, default=2)
    parser.add_argument("--method", choices=METHODS, default="landmarks",
                        help="landmarks: move 3D body points and measure all 32 features (default); "
                             "signals: change angle signals, form features only")
    parser.add_argument("--faults", nargs="+", default=None, choices=FAULTS,
                        help="default: too_shallow trunk_lean asymmetry for landmarks, the four signal "
                             "faults for signals. stance_wide stance_narrow arm_position are landmark-only "
                             "and are for the form_stance_arm feature set")
    parser.add_argument("--roles", nargs="+", default=["train_pool"], choices=["train_pool", "test"],
                        help="split roles to draw source reps from; include test only for flag diagnostics")
    parser.add_argument("--datasets", nargs="+", help="source datasets (default: all)")
    parser.add_argument("--manifest", type=Path, default=ROOT / "data/sample-raw-data/manifests/youtube.json")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    gold_run = args.gold_run or gold / (gold / "LATEST").read_text(encoding="utf-8").strip()
    faults = tuple(args.faults) if args.faults else None
    sources, synthetic = run(gold_run, args.silver, args.output, seed=args.seed, per_fault=args.per_fault,
                             faults=faults, roles=tuple(args.roles), datasets=args.datasets,
                             manifest=args.manifest, method=args.method)
    LOGGER.info("%d synthetic reps from %d eligible source reps -> %s", len(synthetic), len(sources), args.output)
    print(summary(sources, synthetic))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
