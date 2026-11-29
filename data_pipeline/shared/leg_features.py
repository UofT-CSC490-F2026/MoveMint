"""Moving-leg measurements for side leg abduction in hip-relative world metres.

Body lateral/forward axes come from the hips; world y points down. These are
geometric measurements, not inferred diagnoses. Reject low-confidence joints.
"""

import math

import numpy as np

from .arm_features import _angle, _median3, _unit


LEG_FEATURES = (
    "leg_peak_abduction_deg", "leg_knee_min_deg", "leg_forward_deg",
    "leg_hip_hike_norm", "leg_trunk_side_lean_deg",
)
LEG_JOINTS = (11, 12, 23, 24, 25, 26, 27, 28)
LEGS = {"left": (23, 25, 27, 24), "right": (24, 26, 28, 23)}
DOWN = np.array((0.0, 1.0, 0.0))
UP = -DOWN
MIN_VALID_FRACTION = 0.8
TOP_BAND_DEG = 10.0
START_FRAMES = 3


def body_axes(points):
    lateral = points[24] - points[23]
    lateral = _unit(lateral - np.dot(lateral, UP) * UP)
    return None if lateral is None else (lateral, np.cross(UP, lateral))


def leg_measurements(frames):
    """Return (all leg feature values, moving side, valid-frame fraction).

    Abduction is the thigh angle in the body's frontal plane, from down towards
    the moving leg's outside. Forward deviation uses the raised thigh's horizontal
    projection. Hike and lean are relative to the first three valid frames.
    """
    valid = []
    for frame in frames:
        if not frame.get("pose_detected", True):
            continue
        points = {p["joint_id"]: np.array([p[a] for a in "xyz"], dtype=float)
                  for p in frame.get("world_landmarks") or ()
                  if (p.get("visibility") is None or p["visibility"] >= 0.5)
                  and (p.get("presence") is None or p["presence"] >= 0.5)}
        if all(j in points and np.isfinite(points[j]).all() for j in LEG_JOINTS) and body_axes(points) is not None:
            valid.append(points)
    fraction = len(valid) / len(frames) if frames else 0.0
    values = dict.fromkeys(LEG_FEATURES)
    if len(valid) < START_FRAMES or fraction < MIN_VALID_FRACTION:
        return values, None, fraction
    axes = [body_axes(p) for p in valid]
    lifts = {}
    for side, (hip, knee, _, _) in LEGS.items():
        lifts[side] = _median3([math.degrees(math.atan2(np.dot(p[knee] - p[hip], lateral * (1 if side == "right" else -1)),
                                                      np.dot(p[knee] - p[hip], DOWN)))
                               for p, (lateral, _) in zip(valid, axes)])
    side = max(lifts, key=lambda s: np.ptp(lifts[s]))
    hip, knee, ankle, other = LEGS[side]
    lift = lifts[side]
    top = np.flatnonzero(lift >= lift.max() - TOP_BAND_DEG)
    knees = [_angle(valid[i][hip] - valid[i][knee], valid[i][ankle] - valid[i][knee]) for i in top]
    knees = [v for v in knees if v is not None]
    torso = np.median([np.linalg.norm((p[11] + p[12] - p[23] - p[24]) / 2) for p in valid])
    if torso < 1e-8 or not knees:
        return values, None, fraction
    planes, hikes, leans = [], [], []
    for i, (p, (lateral, forward)) in enumerate(zip(valid, axes)):
        thigh = p[knee] - p[hip]
        across = float(np.dot(thigh, lateral * (1 if side == "right" else -1)))
        ahead = abs(float(np.dot(thigh, forward)))
        if i in top and math.hypot(across, ahead) > 1e-6:
            planes.append(math.degrees(math.atan2(ahead, across)))
        hikes.append(float(np.dot(p[hip] - p[other], UP)))
        trunk = (p[11] + p[12] - p[23] - p[24]) / 2
        leans.append(math.degrees(math.atan2(np.dot(trunk, lateral), np.dot(trunk, UP))))
    values.update(leg_peak_abduction_deg=float(lift.max()), leg_knee_min_deg=float(min(knees)),
                  leg_forward_deg=float(np.median(planes)) if planes else None,
                  leg_hip_hike_norm=float((max(hikes[i] for i in top) - np.median(hikes[:START_FRAMES])) / torso),
                  leg_trunk_side_lean_deg=float(np.max(np.abs(np.asarray(leans) - np.median(leans[:START_FRAMES])))))
    return values, side, fraction
