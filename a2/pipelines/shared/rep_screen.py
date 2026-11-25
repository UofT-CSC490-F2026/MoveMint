"""Tell movement in one spot (sit-to-stand) from walking, for webcam sessions.

A sit-to-stand starts and ends in the same place, with the feet planted. Walking to
or from the camera also bends the knees, but the body changes size or position in
the picture. World landmarks are hip-centred and cannot show that, so this uses image
landmarks. Distances are in units of the person's own torso length (about 0.5 m) at
the start of the rep.

The limits come from body proportions and are deliberately loose: an unsteady or
poorly performed rep should be assessed, not dropped. They have not been tested on
labelled walking. Squats and marching on the spot are not told apart from sit-to-stands.
"""

import math

import numpy as np

from .schema import MIN_VISIBILITY


NOT_IN_PLACE = "moved_from_spot"
EDGE_MS = 200  # the hold at each end of the rep
MIN_EDGE_FRAMES = 2
MAX_SIZE_RATIO = 1.3  # leaning and sitting shorten a standing torso in the picture; only approaching lengthens it
MAX_RETURN_TORSOS = 0.5  # hips end this far from where they started, about 25 cm
MAX_FOOT_TRAVEL_TORSOS = 0.75  # sideways, about 35 cm: more than a foot adjustment

SCREEN_CONSTANTS = {
    "edge_ms": str(EDGE_MS),
    "max_size_ratio": str(MAX_SIZE_RATIO),
    "max_return_torsos": str(MAX_RETURN_TORSOS),
    "max_foot_travel_torsos": str(MAX_FOOT_TRAVEL_TORSOS),
}


def aspect_ratio(client):
    """Video width / height, so horizontal and vertical image distances share a unit."""
    width, height = (client or {}).get("video_width"), (client or {}).get("video_height")
    valid = all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0
                for v in (width, height))
    return width / height if valid else 1.0


def _midpoint(points, joints):
    chosen = [points.get(joint) for joint in joints]
    if any(p is None or (p.get("visibility") is not None and p["visibility"] < MIN_VISIBILITY) for p in chosen):
        return (math.nan, math.nan)
    return (sum(p["x"] for p in chosen) / len(chosen), sum(p["y"] for p in chosen) / len(chosen))


def stays_in_place(frames, *, aspect=1.0, standing_start=True):
    """True/False for one rep's sorted PoseFrame rows; None when the picture cannot tell.

    standing_start: the peak-size test needs an upright torso as its reference.
    """
    rows = [(frame["timestamp_ms"], {p["joint_id"]: p for p in frame["image_landmarks"]})
            for frame in frames if frame.get("image_landmarks")]
    if not rows:
        return None
    t = np.array([row[0] for row in rows])
    scale = np.array((aspect, 1.0))
    shoulders, hips, ankles = (np.array([_midpoint(points, joints) for _, points in rows]) * scale
                               for joints in ((11, 12), (23, 24), (27, 28)))
    torso = np.linalg.norm(shoulders - hips, axis=1)
    seen = np.isfinite(torso)
    first, last = seen & (t <= t[0] + EDGE_MS), seen & (t >= t[-1] - EDGE_MS)
    if first.sum() < MIN_EDGE_FRAMES or last.sum() < MIN_EDGE_FRAMES:
        return None
    unit = float(np.median(torso[first]))
    if unit <= 0:
        return None
    # Percentiles and medians ignore single-frame tracking jumps.
    if standing_start and np.percentile(torso[seen], 90) / unit > MAX_SIZE_RATIO:
        return False
    if not 1 / MAX_SIZE_RATIO <= np.median(torso[last]) / unit <= MAX_SIZE_RATIO:
        return False
    moved = np.median(hips[last], axis=0) - np.median(hips[first], axis=0)
    if np.linalg.norm(moved) / unit > MAX_RETURN_TORSOS:
        return False
    feet, feet_seen = ankles[:, 0], np.isfinite(ankles[:, 0])
    if (feet_seen & first).sum() >= MIN_EDGE_FRAMES:
        travel = np.abs(feet[feet_seen] - np.median(feet[feet_seen & first]))
        if np.percentile(travel, 90) / unit > MAX_FOOT_TRAVEL_TORSOS:
            return False
    return True
