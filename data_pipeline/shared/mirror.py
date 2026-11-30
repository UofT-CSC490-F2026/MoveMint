"""Diagnostic reflection of world landmarks; never applied implicitly at inference.

Reflect through a fixed plane, then exchange anatomical left/right IDs. The
default is the YZ plane in world space, not a flip of a camera preview. Choose
a horizontal normal along the body's lateral axis for a body-aligned reflection.
Image landmarks and recording metadata are deliberately outside this operation.
"""

from math import isfinite, sqrt

LEFT_RIGHT_PAIRS = ((1, 4), (2, 5), (3, 6), (7, 8), (9, 10),
                    *((j, j + 1) for j in range(11, 33, 2)))
SWAP = {a: b for pair in LEFT_RIGHT_PAIRS for a, b in (pair, pair[::-1])}


def mirror_world_landmarks(landmarks, *, normal=(1., 0., 0.), origin=(0., 0., 0.)):
    """Return new canonical landmark dicts, preserving confidence and missing data.

    The same plane must be used for the entire recording and its references;
    recomputing the plane for each frame would change the movement itself.
    """
    if len(normal) != 3 or len(origin) != 3 or not all(isfinite(v) for v in (*normal, *origin)):
        raise ValueError("Reflection plane must have finite three-dimensional vectors")
    size = sqrt(sum(v * v for v in normal))
    if size < 1e-8:
        raise ValueError("Reflection normal must be nonzero")
    n = tuple(v / size for v in normal)
    if landmarks is None:
        return None
    result = []
    for point in landmarks:
        row = {**point, "joint_id": SWAP.get(point["joint_id"], point["joint_id"])}
        xyz = [point[k] for k in "xyz"]
        if all(v is not None and isfinite(v) for v in xyz):
            distance = sum((v - o) * a for v, o, a in zip(xyz, origin, n))
            row.update({k: v - 2 * distance * a for k, v, a in zip("xyz", xyz, n)})
        result.append(row)
    return sorted(result, key=lambda p: p["joint_id"])
