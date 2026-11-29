"""Arm-position rule on synthetic sit-to-stand poses."""

from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from data_pipeline.shared.arm_position import classify, compute_arm_position
from data_pipeline.tests.frontend_fixtures import body

WRISTS = (15, 16)


def rep_frames(place_wrists=None, *, hide=()):
    """Stand -> sit -> stand; place_wrists(points) moves the wrists in each frame."""
    bends = list(np.linspace(0, 90, 15)) + [90.0] * 10 + list(np.linspace(90, 0, 15))
    frames = []
    for i, bend in enumerate(bends):
        points = body(bend, 30 * bend / 90)
        if place_wrists is not None:
            place_wrists(points)
        landmarks = [{"joint_id": j, "x": float(x), "y": float(y), "z": float(z),
                      "visibility": 0.0 if j in hide else 1.0}
                     for j, (x, y, z) in enumerate(points)]
        frames.append({"pose_detected": True, "timestamp_ms": 33 * i, "world_landmarks": landmarks})
    return frames


def crossed(points):
    chest = (points[11] + points[12]) / 2 * 0.8 + (points[23] + points[24]) / 2 * 0.2
    points[15], points[16] = chest + (0.05, 0, 0), chest - (0.05, 0, 0)


def on_thighs(points):
    for wrist, hip, knee in ((15, 23, 25), (16, 24, 26)):
        points[wrist] = points[hip] + 0.6 * (points[knee] - points[hip])


def reaching_forward(points):
    for wrist, shoulder in ((15, 11), (16, 12)):
        points[wrist] = points[shoulder] + (0, 0, -0.5)


def one_wrist_slips(points):
    crossed(points)
    points[16] = points[24] + (0, -0.05, 0)


class ArmPositionTests(unittest.TestCase):
    def position(self, place=None, **kwargs):
        result = compute_arm_position(rep_frames(place, **kwargs))
        return result["arm_position"], result["arm_support_type"]

    def test_positions(self):
        self.assertEqual(self.position(crossed), ("crossed", None))
        self.assertEqual(self.position(on_thighs), ("hands_support", "thighs"))
        self.assertEqual(self.position(), ("hands_support", "chair"))  # fixture hands hang beside the hips
        self.assertEqual(self.position(reaching_forward), ("free", None))

    def test_one_low_wrist_is_not_support(self):
        self.assertEqual(self.position(one_wrist_slips), ("crossed", None))

    def test_hidden_wrist_is_ignored(self):
        self.assertEqual(self.position(on_thighs, hide=(16,)), ("hands_support", "thighs"))
        self.assertEqual(self.position(on_thighs, hide=WRISTS), (None, None))

    def test_other_exercises_are_unmeasured(self):
        result = compute_arm_position(rep_frames(on_thighs), "squat")
        self.assertEqual((result["arm_position"], result["left_wrist_height_norm"]), (None, None))
        self.assertEqual(result["arm_position_version"], "arm_position_v1")

    def test_no_knee_bend_or_frames_is_unmeasured(self):
        standing = [frame for frame in rep_frames(on_thighs)[:1]] * 10
        self.assertIsNone(compute_arm_position(standing)["arm_position"])
        self.assertIsNone(compute_arm_position([])["arm_position"])
        self.assertEqual(classify(dict.fromkeys(compute_arm_position([]))), (None, None))


if __name__ == "__main__":
    unittest.main()
