"""Per-rep arm measurements for one-arm raises (shoulder abduction).

Uses only shoulders (11, 12), elbows (13, 14), wrists (15, 16) and hips (23, 24),
so Kinect, mocap and MediaPipe world landmarks all give it. World y points down.
The moving arm is found per rep: the one whose upper arm sweeps the larger angle.

Features (all for the moving arm, one value per rep):
  arm_peak_elevation_deg    largest angle between the upper arm and straight down
  arm_elbow_min_deg         smallest elbow angle while the arm is up (180 = straight)
  arm_plane_deg             which way the raised arm points, seen from above: 0 = straight out to
                            the side, 90 = straight forward or back (median over the top frames)
  arm_shoulder_hike_norm    rise of the moving shoulder over the other one at the top, compared
                            with the rep's start, in torso lengths
  arm_trunk_side_lean_deg   largest sideways tilt of the trunk away from its start-of-rep tilt
"""

import math

import numpy as np


ARM_FEATURES = (
    "arm_peak_elevation_deg", "arm_elbow_min_deg", "arm_plane_deg",
    "arm_shoulder_hike_norm", "arm_trunk_side_lean_deg",
)
ARM_JOINTS = (11, 12, 13, 14, 15, 16, 23, 24)
_SIDES = {"left": (11, 13, 15, 12), "right": (12, 14, 16, 11)}  # shoulder, elbow, wrist, other shoulder
DOWN = np.array((0.0, 1.0, 0.0))
TOP_BAND_DEG = 30.0  # "arm up" = within this of the rep's peak elevation
START_FRAMES = 3  # the rep's first valid frames give its starting posture
MIN_VALID_FRACTION = 0.8


def _unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-8 else None


def _angle(u, v):
    u, v = _unit(u), _unit(v)
    if u is None or v is None:
        return None
    return math.degrees(math.acos(float(np.clip(np.dot(u, v), -1.0, 1.0))))


def _median3(values):
    """Three-frame running median: one tracking spike can't set a peak."""
    a = np.asarray(values, dtype=float)
    if len(a) < 3:
        return a
    padded = np.concatenate(([a[0]], a, [a[-1]]))
    return np.median(np.stack([padded[:-2], padded[1:-1], padded[2:]]), axis=0)


def _points(frame):
    points = {p["joint_id"]: np.array([p["x"], p["y"], p["z"]], dtype=float)
              for p in frame.get("world_landmarks") or ()}
    if not frame.get("pose_detected", True):
        return None
    if not all(j in points and np.isfinite(points[j]).all() for j in ARM_JOINTS):
        return None
    return points


def _body_axes(p):
    """Lateral (left hip to right hip), up, and forward axes of the body in one frame."""
    up = -DOWN
    lateral = p[24] - p[23]
    lateral = _unit(lateral - np.dot(lateral, up) * up)
    if lateral is None:
        return None
    return lateral, up, np.cross(up, lateral)  # forward = the way the person faces


def arm_measurements(frames):
    """Returns (values, moving_side, valid_fraction). values has every ARM_FEATURES key (None if unmeasured)."""
    valid = [p for p in (_points(f) for f in frames) if p is not None]
    fraction = len(valid) / len(frames) if frames else 0.0
    empty = dict.fromkeys(ARM_FEATURES)
    if len(valid) < max(START_FRAMES, 2) or fraction < MIN_VALID_FRACTION:
        return empty, None, fraction
    elevation = {side: _median3([_angle(p[e] - p[s], DOWN) or 0.0 for p in valid])
                 for side, (s, e, _, _) in _SIDES.items()}
    side = max(elevation, key=lambda k: elevation[k].max() - elevation[k].min())
    shoulder, elbow, wrist, other = _SIDES[side]
    lift = elevation[side]
    peak = float(lift.max())
    top = [i for i, value in enumerate(lift) if value >= peak - TOP_BAND_DEG]

    elbows = [_angle(valid[i][shoulder] - valid[i][elbow], valid[i][wrist] - valid[i][elbow]) for i in top]
    elbows = [value for value in elbows if value is not None]

    up = -DOWN
    torso = np.median([np.linalg.norm((p[11] + p[12]) / 2 - (p[23] + p[24]) / 2) for p in valid])
    hikes = [float(np.dot(p[shoulder] - p[other], up)) for p in valid]
    leans, planes = [], []
    for i, p in enumerate(valid):
        axes = _body_axes(p)
        if axes is None:
            leans.append(math.nan)
            continue
        lateral, up, forward = axes
        trunk = (p[11] + p[12]) / 2 - (p[23] + p[24]) / 2
        leans.append(math.degrees(math.atan2(np.dot(trunk, lateral), np.dot(trunk, up))))
        outward = lateral if side == "right" else -lateral  # lateral points from the left hip to the right
        arm = p[elbow] - p[shoulder]
        across, ahead = float(np.dot(arm, outward)), abs(float(np.dot(arm, forward)))
        if i in top and math.hypot(across, ahead) > 1e-6:
            planes.append(math.degrees(math.atan2(ahead, across)))
    leans = np.array(leans)
    values = dict(empty)
    values["arm_peak_elevation_deg"] = peak
    if elbows:
        values["arm_elbow_min_deg"] = float(min(elbows))
    if planes:
        values["arm_plane_deg"] = float(np.median(planes))
    if torso > 1e-8:
        start = np.median(hikes[:START_FRAMES])
        values["arm_shoulder_hike_norm"] = float((max(hikes[i] for i in top) - start) / torso)
    start = np.nanmedian(leans[:START_FRAMES]) if np.isfinite(leans[:START_FRAMES]).any() else math.nan
    if math.isfinite(start) and np.isfinite(leans).any():
        values["arm_trunk_side_lean_deg"] = float(np.nanmax(np.abs(leans - start)))
    return values, side, fraction
