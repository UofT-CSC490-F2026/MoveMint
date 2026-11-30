"""Synthetic browser landmark recordings for the shared camera contract."""
from math import cos, pi, sin

import numpy as np


def abduction_payload(exercise="arm_abduction", *, reps=3, side="right", session="abduction", bad=False, peak=None, rest_frames=14):
    arm = exercise in ("arm_abduction", "shoulder_abduction")
    peak = (90 if arm else 35) if peak is None else peak
    frames, t = [], 0
    weights = [0.] * 60
    for _ in range(reps):
        weights += [0.] * rest_frames + [sin(pi * i / 40) for i in range(41)] + [0.] * rest_frames
    for w in weights:
        p = np.zeros((33, 3))
        p[0] = (0, -.7, 0)
        p[11], p[12], p[23], p[24] = (-.18, -.5, 0), (.18, -.5, 0), (-.1, 0, 0), (.1, 0, 0)
        for limb, sign, shoulder, elbow, wrist, hip, knee, ankle in (
                ("left", -1, 11, 13, 15, 23, 25, 27), ("right", 1, 12, 14, 16, 24, 26, 28)):
            lift = peak * pi / 180 * w if limb == side else 0
            upper = np.array((sign * sin(lift), cos(lift), 0.))
            p[elbow] = p[shoulder] + .3 * (upper if arm else np.array((0., 1., 0.)))
            forearm = upper.copy() if arm else np.array((0., 1., 0.))
            if arm and bad and limb == side:
                axis = np.array((upper[1], -upper[0], 0.))
                axis /= np.linalg.norm(axis)
                bend = 50 * pi / 180 * w
                forearm = upper * cos(bend) + np.cross(axis, upper) * sin(bend)
            p[wrist] = p[elbow] + .25 * forearm
            leg = upper if not arm else np.array((0., 1., 0.))
            p[knee] = p[hip] + .4 * leg
            shank = leg
            if not arm and bad and limb == side:
                axis = np.array((leg[1], -leg[0], 0.))
                axis /= np.linalg.norm(axis)
                bend = 50 * pi / 180 * w
                shank = leg * cos(bend) + np.cross(axis, leg) * sin(bend)
            p[ankle] = p[knee] + .4 * shank
        image = [[.5 + .35 * x, .43 + .5 * y, .1 * z, .99, .99] for x, y, z in p]
        frames.append({"t_ms": t, "n_poses": 1, "world": [list(v) + [.99, .99] for v in p], "image": image})
        t += 50
    return {"payload_version": "1", "participant_id": "person", "session_id": session,
            "exercise_id": exercise, "camera_view": "oblique", "captured_at": "2026-11-29T12:00:00Z",
            "side": side, "calibration": {"start_ms": 0, "end_ms": 3000},
            "client": {"tasks_vision_version": "1.1.1", "model": "pose_landmarker_full", "video_width": 1280, "video_height": 720},
            "frames": frames}
