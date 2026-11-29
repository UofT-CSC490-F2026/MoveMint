"""Coordinate conversion shared by sensor and MediaPipe ingestion pipelines."""

import math
from collections.abc import Mapping


def hip_midpoint(landmarks):
    """Return the {x, y, z} midpoint of joints 23/24, or None if unavailable."""
    by_id = {point["joint_id"]: point for point in landmarks}
    if len(by_id) != len(landmarks):
        raise ValueError("Duplicate landmark IDs")
    if any(joint not in by_id for joint in (23, 24)):
        return None
    if any(not math.isfinite(by_id[joint][axis])
           for joint in (23, 24) for axis in ("x", "y", "z")):
        return None
    return {axis: (by_id[23][axis] + by_id[24][axis]) / 2
            for axis in ("x", "y", "z")}


def normalize_world_landmarks(landmarks):
    """Center metre-valued MediaPipe IDs on the measured hip midpoint.

    Keeps metric scale, axes, confidence, and missing joints. Apply to both
    converted sensors and MediaPipe pose_world_landmarks, never image landmarks.
    Missing/nonfinite hips make the frame unavailable (None).
    """
    landmarks = list(landmarks)
    origin = hip_midpoint(landmarks)
    if origin is None:
        return None
    return [dict(point, **{axis: point[axis] - origin[axis]
                          for axis in origin})
            for point in landmarks
            if all(math.isfinite(point[axis]) for axis in origin)]


# Native Kinect v2 joint indices, not UI-PRMD's Brekel skeleton ordering.
KINECT_V2_TO_MEDIAPIPE = {
    4: 11, 5: 13, 6: 15, 8: 12, 9: 14, 10: 16,
    12: 23, 13: 25, 14: 27, 16: 24, 17: 26, 18: 28,
}


def kinect_world_to_mediapipe(
    joints, *, joint_map=None, source_unit="m", axis_signs=(-1, -1, 1)
):
    """Convert absolute sensor XYZ positions to hip-relative MediaPipe metres."""
    return normalize_world_landmarks(kinect_to_mediapipe_axes(
        joints, joint_map=joint_map, source_unit=source_unit, axis_signs=axis_signs))


def kinect_to_mediapipe_axes(
    joints, *, joint_map=None, source_unit="m", axis_signs=(-1, -1, 1)
):
    """Convert absolute sensor XYZ positions to MediaPipe IDs, axes and metres.

    Points stay in the sensor frame (not hip-centred); use hip_midpoint on the
    result for PoseFrame.hip_world_offset.

    joints is an index->XYZ mapping or indexed sequence. Default mapping/axes
    are for native Kinect v2 camera space (x left, y up, z away). Brekel exports
    need their own mapping and axes. Unmatched joints and nonfinite points are
    omitted; confidence is unknown, not invented. Local offsets must first be
    reconstructed with their parent rotations.
    """
    scales = {"m": 1.0, "cm": 0.01, "mm": 0.001}
    if source_unit not in scales:
        raise ValueError("source_unit must be m, cm, or mm")
    if len(axis_signs) != 3 or any(sign not in (-1, 1) for sign in axis_signs):
        raise ValueError("axis_signs must contain three signs (+1 or -1)")
    joint_map = KINECT_V2_TO_MEDIAPIPE if joint_map is None else joint_map
    if (len(set(joint_map.values())) != len(joint_map)
            or any(type(joint) is not int or not 0 <= joint <= 32
                   for joint in joint_map.values())):
        raise ValueError("joint_map must map to unique MediaPipe IDs 0..32")
    points = []
    for index, joint_id in sorted(joint_map.items(), key=lambda item: item[1]):
        if isinstance(joints, Mapping):
            xyz = joints.get(index)
        else:
            xyz = joints[index] if index < len(joints) else None
        if xyz is None:
            continue
        if len(xyz) != 3:
            raise ValueError("Each joint must contain exactly three coordinates")
        points.append({"joint_id": joint_id,
                       **{axis: float(value) * scales[source_unit] * sign
                          for axis, value, sign in zip(("x", "y", "z"), xyz, axis_signs)},
                       "visibility": None, "presence": None})
    return points


UI_PRMD_PARENTS = (-1, 0, 1, 2, 3, 4, 2, 6, 7, 8, 2, 10, 11, 12,
                   0, 14, 15, 16, 0, 18, 19, 20)
UI_PRMD_TO_MEDIAPIPE = {
    7: 11, 8: 13, 9: 15, 11: 12, 12: 14, 13: 16,
    14: 23, 15: 25, 16: 27, 18: 24, 19: 26, 20: 28,
}


# REHAB24-6 (Zenodo 13305826) 3d_joints: 26 OptiTrack skeleton joints, ordered as in
# its joints_names.txt. BVH-style names: <Side>Arm is the shoulder joint (<Side>Shoulder
# is the clavicle), <Side>ForeArm the elbow, <Side>Hand the wrist, <Side>UpLeg the hip,
# <Side>Leg the knee, <Side>Foot the ankle. Left/right are the subject's own sides,
# as in MediaPipe; check this against a recording before relying on it.
REHAB24_TO_MEDIAPIPE = {
    7: 11, 8: 13, 9: 15, 12: 12, 13: 14, 14: 16,
    16: 23, 17: 25, 18: 27, 21: 24, 22: 26, 23: 28,
}


def _multiply(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3))
                       for j in range(3)) for i in range(3))


def ui_prmd_world_positions(offsets, angles):
    """Forward kinematics for 22 Brekel joints; angles are XYZ degrees.

    Uses the BVH ZXY channel composition: Rz(z) @ Rx(x) @ Ry(y),
    column vectors, parent-world @ local. The paper's YXZ reading
    (Ry @ Rx @ Rz) put seated ankles above the hips; ZXY keeps the legs
    below the hips in every m05 frame and matches the root's vertical rise. Root translation is absolute.
    Nonfinite parents propagate missing data to their descendants.
    """
    if len(offsets) != 22 or len(angles) != 22:
        raise ValueError("UI-PRMD requires 22 joints in positions and angles")
    positions, rotations = [], []
    for index, parent in enumerate(UI_PRMD_PARENTS):
        x, y, z = (math.radians(value) for value in angles[index])
        if all(math.isfinite(value) for value in (x, y, z)):
            cx, sx, cy, sy, cz, sz = (math.cos(x), math.sin(x), math.cos(y),
                                     math.sin(y), math.cos(z), math.sin(z))
            rx = ((1, 0, 0), (0, cx, -sx), (0, sx, cx))
            ry = ((cy, 0, sy), (0, 1, 0), (-sy, 0, cy))
            rz = ((cz, -sz, 0), (sz, cz, 0), (0, 0, 1))
            rotation = _multiply(_multiply(rz, rx), ry)
        else:
            rotation = ((math.nan,) * 3,) * 3
        if parent == -1:
            positions.append(tuple(offsets[index]))
            rotations.append(rotation)
        else:
            positions.append(tuple(positions[parent][i] + sum(
                rotations[parent][i][k] * offsets[index][k] for k in range(3))
                for i in range(3)))
            rotations.append(_multiply(rotations[parent], rotation))
    return positions
