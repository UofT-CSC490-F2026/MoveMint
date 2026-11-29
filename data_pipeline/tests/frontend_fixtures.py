"""Synthetic frontend session payloads (payload_version 1) for tests and examples.

A session is a standing-still calibration, a sit-down, then n_reps seated ->
standing -> seated cycles. tilt_deg pitches the camera about its x axis.

Write an example payload: python -m data_pipeline.tests.frontend_fixtures OUT.json
"""

import json
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from data_pipeline.tests.gold_fixtures import pose


SEATED_BEND = 90.0
PEAK_LEAN = 30.0
# Joint IDs without a gold_fixtures position copy a nearby joint (face, hands, feet).
_FILL = {**{j: None for j in range(11)}, 17: 15, 19: 15, 21: 15, 18: 16, 20: 16, 22: 16,
         29: 27, 31: 27, 30: 28, 32: 28}


def _ease(progress):
    return (1 - math.cos(math.pi * min(max(progress, 0.0), 1.0))) / 2


def motion(n_reps, calibration_s=3.0, sway=0.0):
    """Piecewise (duration_s, start_bend, end_bend) phases; sway bends the knees during calibration."""
    phases = [(calibration_s, 0.0, 0.0, sway), (1.0, 0.0, SEATED_BEND, 0.0)]
    for _ in range(n_reps):
        phases += [(1.0, SEATED_BEND, SEATED_BEND, 0.0), (1.5, SEATED_BEND, 0.0, 0.0),
                   (0.6, 0.0, 0.0, 0.0), (1.5, 0.0, SEATED_BEND, 0.0)]
    phases.append((1.0, SEATED_BEND, SEATED_BEND, 0.0))
    return phases


def body(bend, lean):
    """33 world landmarks (metres, hip-centred, y down) for a knee bend and trunk lean."""
    points = {p["joint_id"]: np.array((p["x"], p["y"], p["z"])) for p in pose(bend, lean)}
    head = (points[11] + points[12]) / 2 + np.array((0.0, -0.15, 0.0))
    for joint, source in _FILL.items():
        points[joint] = head + np.array(((joint - 5) * 0.01, 0.0, 0.0)) if source is None else points[source]
    return np.array([points[j] for j in range(33)])


def session_payload(n_reps=3, *, fps=30.0, tilt_deg=0.0, sway=0.0, seed=0, session_id="sess-0001",
                    participant_id="user-1", captured_at="2026-10-23T14:00:00Z", calibration_s=3.0,
                    duplicate_every=0, multi_pose_every=0, camera_view="front"):
    rng = np.random.default_rng(seed)
    tilt = math.radians(tilt_deg)
    rotation = np.array(((1, 0, 0), (0, math.cos(tilt), -math.sin(tilt)), (0, math.sin(tilt), math.cos(tilt))))
    frames, elapsed = [], 0.0
    for duration, start, end, sway_deg in motion(n_reps, calibration_s, sway):
        n = int(round(duration * fps))
        for i in range(n):
            progress = i / n
            bend = start + (end - start) * _ease(progress) + sway_deg * abs(math.sin(4 * math.pi * progress))
            lean = PEAK_LEAN * math.sin(math.pi * progress) if start != end else 0.0
            world = body(bend, lean) + rng.normal(0, 0.002, (33, 3))
            image = np.column_stack((0.5 + 0.4 * world[:, 0], 0.45 + 0.4 * world[:, 1], 0.1 * world[:, 2]))
            world = world @ rotation.T
            index = len(frames)
            frames.append({
                "t_ms": round(elapsed * 1000 + 1000 * i / fps, 3),
                "n_poses": 2 if multi_pose_every and index % multi_pose_every == multi_pose_every - 1 else 1,
                "image": [[round(float(v), 5) for v in p] + [0.95, 0.99] for p in image],
                "world": [[round(float(v), 5) for v in p] + [0.95, 0.99] for p in world],
            })
            if duplicate_every and index % duplicate_every == duplicate_every - 1:
                frames.append(dict(frames[-1]))
        elapsed += n / fps
    return {"payload_version": "1", "session_id": session_id, "participant_id": participant_id,
            "exercise_id": "sit_to_stand", "captured_at": captured_at, "camera_view": camera_view,
            "calibration": {"start_ms": 0, "end_ms": int(calibration_s * 1000)},
            "client": {"tasks_vision_version": "0.10.21", "model": "pose_landmarker_full", "num_poses": 2,
                       "video_width": 640, "video_height": 480, "user_agent": "synthetic"},
            "frames": frames}


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "frontend_example_session.json")
    out.write_text(json.dumps(session_payload(n_reps=3, tilt_deg=10.0)), encoding="utf-8")
    print(out)
