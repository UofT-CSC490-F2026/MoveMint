"""Dimensionless sit-to-stand measurements from MediaPipe world coordinates."""

from math import acos, degrees, isfinite, sqrt
from statistics import median

JOINTS = (11, 12, 23, 24, 25, 26, 27, 28)
RESPONSES = {
    "extension": ("If comfortable, try standing a little taller.", "Please gently straighten a little more as you stand."),
    "depth": ("If comfortable, try returning a little closer to the chair.", "Please ease back toward your seated position."),
    "trunk_lean": ("Please try keeping your chest a little more upright.", "If comfortable, try leaning your chest forward a little less."),
    "asymmetry": ("Please try moving both legs together more evenly.", "If comfortable, try keeping the movement even on both sides."),
}


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def norm(v):
    return sqrt(sum(x * x for x in v))


def angle(u, v):
    size = norm(u) * norm(v)
    if size < 1e-8:
        raise ValueError("Degenerate limb")
    return degrees(acos(max(-1., min(1., sum(x * y for x, y in zip(u, v)) / size))))


def percentile(values, q):
    values = sorted(values)
    index = (len(values) - 1) * q
    lower = int(index)
    return values[lower] + (values[min(lower + 1, len(values) - 1)] - values[lower]) * (index - lower)


def points(frame):
    world = frame.get("world")
    if frame.get("n_poses") != 1 or not world or len(world) != 33:
        return None
    result = {}
    for joint in JOINTS:
        row = world[joint]
        if not row or len(row) < 3 or any(v is None or not isfinite(v) for v in row[:3]):
            return None
        if any(v is not None and (not isfinite(v) or v < .5) for v in row[3:5]):
            return None
        result[joint] = row[:3]
    return result


def torso(p):
    return tuple((p[11][i] + p[12][i] - p[23][i] - p[24][i]) / 2 for i in range(3))


def measure(frames, calibration, camera_view=None):
    """Angles remove body scale and individual limb-length effects.

    Normalize each limb independently through vector lengths, rather than using
    pixel height or assuming equal femur/tibia proportions. Standing calibration
    supplies the person's upright direction, including camera pitch and roll.
    """
    upright = [torso(p) for f in calibration if (p := points(f)) is not None]
    if len(upright) < 5:
        return None
    vertical = tuple(median(v[i] for v in upright) for i in range(3))
    samples = []
    for frame in frames:
        p = points(frame)
        if p is None:
            continue
        try:
            left = angle(sub(p[23], p[25]), sub(p[27], p[25]))
            right = angle(sub(p[24], p[26]), sub(p[28], p[26]))
            lean = angle(torso(p), vertical)
            samples.append(((left + right) / 2, lean, abs(left - right)))
        except ValueError:
            continue
    # Require coverage of the entire rep, not just a few visible samples.
    if len(samples) < 8 or len(samples) < .8 * len(frames):
        return None
    knees, leans, differences = zip(*samples)
    values = {
        "extension": max(0., 170 - percentile(knees, .9)) / 25,
        "depth": max(0., percentile(knees, .1) - 110) / 35,
        "trunk_lean": max(0., percentile(leans, .9) - 45) / 30,
    }
    # Bilateral comparisons are unreliable when the far leg is hidden in side view.
    if camera_view == "front":
        values["asymmetry"] = max(0., percentile(differences, .9) - 10) / 25
    return {key: round(min(1., value), 6) for key, value in values.items()}
