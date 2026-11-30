"""Completed single-limb abduction cycles for live and durable frontend sessions.

Detection thresholds identify attempts, not correct form. Assessment uses the
same arm/leg measurements as offline training. Frame indices remain half-open.
"""

import math
from statistics import median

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
MAX_GAP_MS = 500
ARM_DETECTION_JOINTS = (11, 12, 13, 14, 23, 24)
LEG_DETECTION_JOINTS = (11, 12, 23, 24, 25, 26)


def _points(frame, joints):
    if not frame.get("pose_detected"):
        return None
    p = {v["joint_id"]: np.array([v[k] for k in "xyz"], dtype=float)
         for v in frame.get("world_landmarks") or ()
         if all(v.get(k) is None or v[k] >= .5 for k in ("visibility", "presence"))}
    return p if all(j in p and np.isfinite(p[j]).all() for j in joints) else None


def abduction_observations(frames, exercise_id, calibration_frames):
    """Compact unsmoothed angles; live contexts retain these instead of old poses."""
    joints = ARM_DETECTION_JOINTS if exercise_id == "shoulder_abduction" else LEG_DETECTION_JOINTS
    limbs = ((11, 13), (12, 14)) if exercise_id == "shoulder_abduction" else ((23, 25), (24, 26))
    reference = [p for f in (calibration_frames or frames[:5]) if (p := _points(f, joints)) is not None]
    if len(reference) < 5:
        return []
    neutral = [np.median([p[e] - p[h] for p in reference], axis=0) for h, e in limbs]
    observations = []
    for frame in frames:
        p = _points(frame, joints)
        angles = [_angle(p[e] - p[h], n) for (h, e), n in zip(limbs, neutral)] if p is not None else []
        valid = len(angles) == 2 and all(a is not None and math.isfinite(a) for a in angles)
        observations.append({"timestamp_ms": frame["timestamp_ms"], "frame_index": frame["frame_index"],
                             "angles": angles if valid else None})
    return observations


def segment_abduction_observations(frames, exercise_id, side=None):
    """Rest -> excursion -> rest from the same ordered signal in live/saved sets."""
    rest_deg, attempt_deg = (LEG_REST_DEG, LEG_ATTEMPT_DEG) if exercise_id == "side_leg_raise" else (REST_DEG, ATTEMPT_DEG)
    segments, anchor, active, returned, previous = [], None, False, None, None
    lifting = None
    peak = 0.
    floor = None
    history = [[], []]
    for i, f in enumerate(frames):
        t = f["timestamp_ms"]
        angles = f["angles"]
        valid = angles is not None
        if previous is not None and t - previous > MAX_GAP_MS:
            anchor, active, returned = None, False, None
            lifting = None
            peak = 0.
            floor = None
            history = [[], []]
        if not valid:
            # Never bridge an unseen hold, but allow a brief occlusion mid-lift.
            returned, lifting = None, None
            if not active:
                anchor = None
                peak = 0.
            continue
        previous = t
        for h, value in zip(history, angles):
            h.append(value)
            del h[:-3]
        angles = [median(h) for h in history]
        excursion = angles[0] if side == "left" else angles[1] if side == "right" else max(angles)
        if not active:
            floor = min(floor if floor is not None else excursion, excursion)
        if active:
            peak = max(peak, excursion)
        # Match the smoothed, offset-tolerant browser return signal. Quality and
        # correctness still use every required joint in measure_exercise below.
        excursion_range = peak - floor
        return_deg = floor + (min(excursion_range / 2, max(rest_deg,
            min(12. if exercise_id == "side_leg_raise" else 25., excursion_range / 4))) if active else rest_deg)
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
                floor = excursion
                peak, lifting = 0., None
        else:
            returned = None
    return segments


def segment_abductions(frames, exercise_id, calibration_frames=None, side=None):
    return segment_abduction_observations(abduction_observations(frames, exercise_id, calibration_frames), exercise_id, side)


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
