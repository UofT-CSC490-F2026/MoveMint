"""Camera and pose calibration from a short standing-still capture.

MediaPipe world landmarks follow the camera's axes, not gravity, so a tilted
laptop webcam shifts every vertical-axis feature (trunk lean, pelvis rise) by a
constant. While the person stands still, mid-ankle -> mid-shoulder approximates
gravity's up direction; rotating it onto UP removes the tilt. Joint angles are
unchanged by the rotation. The capture also checks framing and visibility, and
records body-segment lengths and the person's standing knee angle.

A failed check leaves the rotation at identity and is reported in
calibration_status, so downstream rows are kept but flagged, never silently fixed.
"""

import math
import warnings

import numpy as np

from .features import REQUIRED_JOINTS, UP, angle, landmark_array
from .gold_schema import CALIBRATION_VERSION


MIN_CALIBRATION_FRAMES = 15
MIN_VISIBLE_FRAC = 0.9  # frames with every required joint present
MIN_IN_FRAME_FRAC = 0.9  # frames with every required joint inside the image
MAX_MOTION_STD_M = 0.05  # spread of shoulder/ankle positions while "still"
MIN_STANDING_KNEE_DEG = 140.0
MAX_TILT_DEG = 30.0
# Single-frame tracker flips (seen in webcam sessions right after a lost frame): the skeleton
# comes back upside down with full visibility. No real sit-to-stand puts the shoulders below the
# hips or the ankles level with the hips, even with a tilted camera (<= MAX_TILT_DEG).
MAX_PLAUSIBLE_LEAN_DEG = 90.0
MIN_ANKLE_DROP_M = 0.05

CALIBRATION_CONSTANTS = {
    "min_calibration_frames": str(MIN_CALIBRATION_FRAMES),
    "min_visible_frac": str(MIN_VISIBLE_FRAC),
    "min_in_frame_frac": str(MIN_IN_FRAME_FRAC),
    "max_motion_std_m": str(MAX_MOTION_STD_M),
    "min_standing_knee_deg": str(MIN_STANDING_KNEE_DEG),
    "max_tilt_deg": str(MAX_TILT_DEG),
    "max_plausible_lean_deg": str(MAX_PLAUSIBLE_LEAN_DEG),
    "min_ankle_drop_m": str(MIN_ANKLE_DROP_M),
}

IDENTITY = np.eye(3)


def rotation_between(source, target):
    """Rodrigues rotation matrix taking unit vector source onto unit vector target."""
    source = np.asarray(source, dtype=float) / np.linalg.norm(source)
    target = np.asarray(target, dtype=float) / np.linalg.norm(target)
    axis = np.cross(source, target)
    sin, cos = np.linalg.norm(axis), float(source @ target)
    if sin < 1e-9:
        if cos > 0:
            return IDENTITY.copy()
        raise ValueError("cannot calibrate an upside-down pose")
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return IDENTITY + k + k @ k * ((1 - cos) / sin ** 2)


def _in_frame(frame):
    image = {point["joint_id"]: point for point in frame.get("image_landmarks") or ()}
    if not image:
        return None
    return all(joint in image and 0 <= image[joint]["x"] <= 1 and 0 <= image[joint]["y"] <= 1
               for joint in REQUIRED_JOINTS)


def _median_length(positions, pairs):
    lengths = [np.linalg.norm(positions[:, a] - positions[:, b], axis=1) for a, b in pairs]
    values = np.concatenate(lengths)
    values = values[np.isfinite(values)]
    return float(np.median(values)) if len(values) else None


def _float(value):
    return float(value) if value is not None and math.isfinite(value) else None


def reject_implausible(frames):
    """(frames, count): upside-down trunks or ankles not below the hips become failed detections.

    Uses camera axes, so apply before calibration; the thresholds leave room for MAX_TILT_DEG.
    """
    positions, detected = landmark_array(frames)
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN ankles: no ankle check for that frame
        trunk = positions[:, [11, 12]].mean(axis=1) - positions[:, [23, 24]].mean(axis=1)
        lean = np.degrees(np.arccos(np.clip(trunk @ UP / np.linalg.norm(trunk, axis=1), -1.0, 1.0)))
        drop = np.nanmean(positions[:, [27, 28], 1], axis=1) - positions[:, [23, 24], 1].mean(axis=1)
    bad = detected & ((lean > MAX_PLAUSIBLE_LEAN_DEG) | (drop < MIN_ANKLE_DROP_M))
    cleaned = [dict(frame, pose_detected=False, image_landmarks=None, world_landmarks=None,
                    hip_world_offset=None) if flag else frame for frame, flag in zip(frames, bad)]
    return cleaned, int(bad.sum())


def calibrate(frames, start_ms=None, end_ms=None):
    """Calibration dict for one recording's sorted PoseFrame rows in [start_ms, end_ms).

    Keys follow SESSION_CALIBRATION_SCHEMA (without IDs and run ID); rotation is a
    3x3 numpy array, identity unless calibration_status is ok.
    """
    result = {"calibration_version": CALIBRATION_VERSION, "calibration_start_ms": start_ms,
              "calibration_end_ms": end_ms, "n_frames": 0, "visible_frac": None, "in_frame_frac": None,
              "motion_std_m": None, "calibration_status": "no_calibration", "camera_tilt_deg": None,
              "up_x": None, "up_y": None, "up_z": None, "rotation": IDENTITY.copy(),
              "thigh_length_m": None, "shank_length_m": None, "torso_length_m": None,
              "knee_stand_ref_deg": None}
    if start_ms is None or end_ms is None:
        return result
    window = [frame for frame in frames if start_ms <= frame["timestamp_ms"] < end_ms]
    result["n_frames"] = len(window)
    if len(window) < MIN_CALIBRATION_FRAMES:
        result["calibration_status"] = "too_few_frames"
        return result

    positions, _ = landmark_array(window)
    visible = np.all(np.isfinite(positions[:, list(REQUIRED_JOINTS), :]), axis=(1, 2))
    result["visible_frac"] = float(visible.mean())
    framed = [flag for flag in map(_in_frame, window) if flag is not None]
    result["in_frame_frac"] = float(np.mean(framed)) if framed else None
    p = positions[visible]
    if len(p):
        shoulders, ankles = p[:, [11, 12]].mean(axis=1), p[:, [27, 28]].mean(axis=1)
        result["motion_std_m"] = float(max(np.linalg.norm(shoulders.std(axis=0)),
                                           np.linalg.norm(ankles.std(axis=0))))
        knees = np.concatenate([angle(p[:, 23], p[:, 25], p[:, 27]), angle(p[:, 24], p[:, 26], p[:, 28])])
        result["knee_stand_ref_deg"] = float(np.median(knees))
        result["thigh_length_m"] = _median_length(p, ((23, 25), (24, 26)))
        result["shank_length_m"] = _median_length(p, ((25, 27), (26, 28)))
        trunk = np.linalg.norm(shoulders - p[:, [23, 24]].mean(axis=1), axis=1)
        result["torso_length_m"] = float(np.median(trunk))
        up = np.median(shoulders - ankles, axis=0)
        up /= np.linalg.norm(up)
        result.update(up_x=float(up[0]), up_y=float(up[1]), up_z=float(up[2]),
                      camera_tilt_deg=float(np.degrees(np.arccos(np.clip(up @ UP, -1.0, 1.0)))))

    if result["visible_frac"] < MIN_VISIBLE_FRAC or not len(p):
        status = "joints_not_visible"
    elif result["in_frame_frac"] is not None and result["in_frame_frac"] < MIN_IN_FRAME_FRAC:
        status = "out_of_frame"
    elif result["motion_std_m"] > MAX_MOTION_STD_M:
        status = "not_still"
    elif result["knee_stand_ref_deg"] < MIN_STANDING_KNEE_DEG:
        status = "not_standing"
    elif result["camera_tilt_deg"] > MAX_TILT_DEG:
        status = "tilt_too_large"
    else:
        status = "ok"
        result["rotation"] = rotation_between((result["up_x"], result["up_y"], result["up_z"]), UP)
    result["calibration_status"] = status
    for name in ("visible_frac", "in_frame_frac", "motion_std_m", "camera_tilt_deg", "knee_stand_ref_deg"):
        result[name] = _float(result[name])
    return result


def apply_rotation(frames, rotation):
    """New PoseFrame rows with world landmarks rotated about the hip origin; image landmarks unchanged."""
    rotation = np.asarray(rotation, dtype=float)
    if np.allclose(rotation, IDENTITY):
        return list(frames)
    rotated = []
    for frame in frames:
        world = frame.get("world_landmarks")
        if world:
            points = rotation @ np.array([[point["x"], point["y"], point["z"]] for point in world]).T
            world = [dict(point, x=float(x), y=float(y), z=float(z))
                     for point, (x, y, z) in zip(world, points.T)]
        rotated.append(dict(frame, world_landmarks=world))
    return rotated
