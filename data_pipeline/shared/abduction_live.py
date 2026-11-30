"""Completed single-limb abduction cycles for live and durable frontend sessions.

Detection thresholds identify attempts, not correct form. Assessment uses the
same arm/leg measurements as offline training. Frame indices remain half-open.
"""

import math

import numpy as np

from .arm_features import ARM_FEATURES, ARM_JOINTS, arm_measurements, _angle
from .leg_features import LEG_FEATURES, LEG_JOINTS, leg_measurements
from .features import FEATURE_NAMES

EXERCISES = ("shoulder_abduction", "side_leg_raise")
MEASUREMENTS = (*ARM_FEATURES, *LEG_FEATURES)
REST_DEG = 8.
ATTEMPT_DEG = 12.
LEG_REST_DEG = 4.
LEG_ATTEMPT_DEG = 6.
DWELL_MS = 200
MAX_GAP_MS = 250


def _points(frame, joints):
    if not frame.get("pose_detected"):
        return None
    p = {v["joint_id"]: np.array([v[k] for k in "xyz"], dtype=float)
         for v in frame.get("world_landmarks") or ()
         if all(v.get(k) is None or v[k] >= .5 for k in ("visibility", "presence"))}
    return p if all(j in p and np.isfinite(p[j]).all() for j in joints) else None


def segment_abductions(frames, exercise_id, calibration_frames=None, side=None):
    """Rest -> excursion -> rest with dwell, no counting across tracking gaps."""
    joints = ARM_JOINTS if exercise_id == "shoulder_abduction" else LEG_JOINTS
    limbs = ((11, 13), (12, 14)) if exercise_id == "shoulder_abduction" else ((23, 25), (24, 26))
    # Match the browser's attempt detector, independently of form acceptance.
    rest_deg, attempt_deg = (LEG_REST_DEG, LEG_ATTEMPT_DEG) if exercise_id == "side_leg_raise" else (REST_DEG, ATTEMPT_DEG)
    reference = [p for f in (calibration_frames or frames[:5]) if (p := _points(f, joints)) is not None]
    if len(reference) < 5:
        return []
    neutral = [np.median([p[e] - p[h] for p in reference], axis=0) for h, e in limbs]
    segments, anchor, active, returned, previous = [], None, False, None, None
    lifting = None
    peak = 0.
    floor = None
    for i, f in enumerate(frames):
        t = f["timestamp_ms"]
        p = _points(f, joints)
        angles = [_angle(p[e] - p[h], n) for (h, e), n in zip(limbs, neutral)] if p is not None else []
        valid = len(angles) == 2 and all(a is not None and math.isfinite(a) for a in angles)
        if previous is not None and t - previous > MAX_GAP_MS:
            anchor, active, returned = None, False, None
            lifting = None
            peak = 0.
            floor = None
        if not valid:
            # Never bridge an unseen hold, but allow a brief occlusion mid-lift.
            returned, lifting = None, None
            if not active:
                anchor = None
                peak = 0.
            continue
        previous = t
        excursion = angles[0] if side == "left" else angles[1] if side == "right" else max(angles)
        if not active:
            floor = min(floor if floor is not None else excursion, excursion) if exercise_id == "side_leg_raise" else 0.
        if active:
            peak = max(peak, excursion)
        # Preserve the normal return window while requiring shallow lifts to lower.
        return_deg = floor + (min(REST_DEG, (peak - floor) / 2) if active and exercise_id == "side_leg_raise" else rest_deg)
        if not active:
            if excursion <= floor + rest_deg + 1e-6:
                lifting = None
                peak = 0.
                if anchor is None:
                    anchor = i
            elif excursion >= floor + attempt_deg and anchor is not None:
                # Match the browser: keep the starting pose while the initial
                # dwell elapses, including a lift begun just after calibration.
                # Retain three frames before excursion for the form measurements.
                if t - frames[anchor]["timestamp_ms"] >= DWELL_MS:
                    lifting = i if lifting is None else lifting
                    peak = max(peak, excursion)
                    if t - frames[lifting]["timestamp_ms"] >= DWELL_MS:
                        anchor = max(anchor, lifting - 3)
                        active = True
                        lifting = None
                else:
                    lifting = None
                    peak = 0.
            else:
                lifting = None
                peak = 0.
        elif excursion <= return_deg + 1e-6:
            returned = i if returned is None else returned
            if t - frames[returned]["timestamp_ms"] >= DWELL_MS:
                end = returned + 1
                segments.append({"start_frame": frames[anchor]["frame_index"],
                                 "end_frame": frames[end]["frame_index"],
                                 "start_ms": frames[anchor]["timestamp_ms"],
                                 "end_ms": frames[end]["timestamp_ms"]})
                anchor, active, returned = returned, False, None
                floor = excursion if exercise_id == "side_leg_raise" else 0.
                peak, lifting = 0., None
        else:
            returned = None
    return segments


def segment_exercise(frames, exercise_id, *, standing_deg=155., calibration_frames=None, side=None):
    if exercise_id in EXERCISES:
        return segment_abductions(frames, exercise_id, calibration_frames, side)
    from .segmentation import segment_frames
    return segment_frames(frames, standing_deg=standing_deg, include_partial=True)


def measure_exercise(frames, exercise_id, start_ms, end_ms):
    """Return canonical session values and nullable exercise-specific measurements."""
    if exercise_id not in EXERCISES:
        from .features import compute_rep_features
        values, _ = compute_rep_features(frames, start_ms, end_ms)
        return {**dict.fromkeys(MEASUREMENTS), "moving_side": None, **values}
    arm = exercise_id == "shoulder_abduction"
    joints = ARM_JOINTS if arm else LEG_JOINTS
    checked = [f if _points(f, joints) is not None else dict(f, pose_detected=False, world_landmarks=None) for f in frames]
    measured, side, fraction = (arm_measurements if arm else leg_measurements)(checked)
    duration = end_ms - start_ms
    usable = (len(frames) >= 8 and duration >= 500 and fraction >= .8
              and all(v is not None and math.isfinite(v) for v in measured.values()))
    return {**dict.fromkeys(FEATURE_NAMES), **dict.fromkeys(MEASUREMENTS), **measured,
            "moving_side": side, "rep_duration_ms": duration, "rise_duration_ms": None,
            "start_posture": "standing", "signal_leg": "both", "n_frames": len(frames),
            "detection_rate": fraction, "was_resampled": False, "is_usable": usable,
            "exclusion_reason": None if usable else "too_short" if duration < 500 else "low_detection_rate"}
