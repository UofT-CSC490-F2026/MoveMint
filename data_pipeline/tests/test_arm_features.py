"""Arm-raise measurements: moving arm, height, elbow, arm plane, shoulder hike and trunk lean."""

import math
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.exercise_gold import build_gold
from data_pipeline.shared.arm_features import ARM_FEATURES, arm_measurements
from data_pipeline.tests.gold_fixtures import write_silver

DOWN, UP = np.array((0.0, 1.0, 0.0)), np.array((0.0, -1.0, 0.0))
FORWARD = np.array((0.0, 0.0, -1.0))  # the way the body below faces: cross(up, lateral)


def rotate(v, axis, degrees):
    axis = axis / np.linalg.norm(axis)
    t = math.radians(degrees)
    return v * math.cos(t) + np.cross(axis, v) * math.sin(t) + axis * np.dot(axis, v) * (1 - math.cos(t))


def arm_pose(elevation, *, side="right", elbow_bend=0.0, forward=0.0, hike=0.0, lean=0.0):
    """Standing body, hips at y=0, one arm raised `elevation` degrees from straight down."""
    hips = {23: np.array((0.1, 0.0, 0.0)), 24: np.array((-0.1, 0.0, 0.0))}
    lateral = {"right": np.array((-1.0, 0.0, 0.0)), "left": np.array((1.0, 0.0, 0.0))}
    p = {**hips, 11: np.array((0.18, -0.5, 0.0)), 12: np.array((-0.18, -0.5, 0.0)),
         25: np.array((0.1, 0.45, 0.0)), 26: np.array((-0.1, 0.45, 0.0)),
         27: np.array((0.1, 0.9, 0.0)), 28: np.array((-0.1, 0.9, 0.0))}
    for s, (shoulder, elbow, wrist) in {"left": (11, 13, 15), "right": (12, 14, 16)}.items():
        if s == side:
            out = math.cos(math.radians(forward)) * lateral[s] + math.sin(math.radians(forward)) * FORWARD
            d = math.cos(math.radians(elevation)) * DOWN + math.sin(math.radians(elevation)) * out
            p[shoulder] = p[shoulder] + hike * UP
            normal = np.cross(d, FORWARD) if abs(np.dot(d, FORWARD)) < 0.99 else lateral[s]
            forearm = rotate(d, normal, elbow_bend)
        else:
            d = forearm = DOWN
        p[elbow] = p[shoulder] + 0.3 * d
        p[wrist] = p[elbow] + 0.25 * forearm
    if lean:
        centre = (hips[23] + hips[24]) / 2
        for j in (11, 12, 13, 14, 15, 16):
            p[j] = centre + rotate(p[j] - centre, FORWARD, lean)
    return [{"joint_id": j, "x": v[0], "y": v[1], "z": v[2], "visibility": None, "presence": None}
            for j, v in sorted(p.items())]


def rep(peak=150.0, n=40, hold=3, **faults):
    """Stands still for `hold` frames, then raises and lowers; faults grow with the raise."""
    frames = []
    for i in range(n):
        s = math.sin(math.pi * max(0, i - hold) / (n - 1 - hold))
        scaled = {k: v * s for k, v in faults.items() if k != "side"}
        frames.append({"frame_index": i, "timestamp_ms": i * 33, "pose_detected": True,
                       "world_landmarks": arm_pose(10 + (peak - 10) * s, side=faults.get("side", "right"), **scaled)})
    return frames


class ArmFeatureTests(unittest.TestCase):
    def test_correct_raise(self):
        values, side, fraction = arm_measurements(rep())
        self.assertEqual((side, fraction), ("right", 1.0))
        self.assertAlmostEqual(values["arm_peak_elevation_deg"], 150, delta=1)
        self.assertAlmostEqual(values["arm_elbow_min_deg"], 180, delta=0.5)
        self.assertLess(values["arm_plane_deg"], 1)
        self.assertAlmostEqual(values["arm_shoulder_hike_norm"], 0, delta=0.01)
        self.assertAlmostEqual(values["arm_trunk_side_lean_deg"], 0, delta=0.5)

    def test_finds_the_left_arm(self):
        values, side, _ = arm_measurements(rep(side="left"))
        self.assertEqual(side, "left")
        self.assertAlmostEqual(values["arm_peak_elevation_deg"], 150, delta=1)

    def test_low_raise(self):
        self.assertAlmostEqual(arm_measurements(rep(peak=100))[0]["arm_peak_elevation_deg"], 100, delta=1)

    def test_bent_elbow(self):
        self.assertAlmostEqual(arm_measurements(rep(elbow_bend=40))[0]["arm_elbow_min_deg"], 140, delta=2)

    def test_arm_forward(self):
        # the fault grows with the raise, so the top frames span about 24-30 degrees
        self.assertAlmostEqual(arm_measurements(rep(forward=30))[0]["arm_plane_deg"], 28, delta=2.5)

    def test_shoulder_hike(self):
        # 0.05 m on a torso of about 0.5 m
        self.assertAlmostEqual(arm_measurements(rep(hike=0.05))[0]["arm_shoulder_hike_norm"], 0.1, delta=0.01)

    def test_trunk_side_lean(self):
        self.assertAlmostEqual(arm_measurements(rep(lean=10))[0]["arm_trunk_side_lean_deg"], 10, delta=0.5)

    def test_one_spike_does_not_set_the_peak(self):
        frames = rep(peak=100)
        frames[5]["world_landmarks"] = arm_pose(175)
        self.assertAlmostEqual(arm_measurements(frames)[0]["arm_peak_elevation_deg"], 100, delta=1)

    def test_missing_arm_joints(self):
        frames = rep()
        for f in frames:
            f["world_landmarks"] = [p for p in f["world_landmarks"] if p["joint_id"] not in (14, 16)]
        values, side, fraction = arm_measurements(frames)
        self.assertEqual((side, fraction), (None, 0.0))
        self.assertTrue(all(values[k] is None for k in ARM_FEATURES))


class ArmGoldTests(unittest.TestCase):
    def write(self, root, exercise, raises, n_participants=2):
        # Two people: a labelled dataset needs one held out as test (exercise_gold.exercise_splits).
        folder = write_silver(root / "silver", f"ui_prmd_{exercise}", n_participants=n_participants, reps=len(raises))
        r = pq.read_table(folder / "recordings.parquet")
        r = r.set_column(r.schema.get_field_index("exercise_id"), r.schema.field("exercise_id"),
                         pa.array([exercise] * r.num_rows))
        pq.write_table(r, folder / "recordings.parquet")
        f = pq.read_table(folder / "pose_frames.parquet").to_pylist()
        counts = {}
        for row in f:
            counts[row["recording_id"]] = counts.get(row["recording_id"], 0) + 1
        ids = sorted(counts)
        for row in f:
            peak = raises[ids.index(row["recording_id"]) % len(raises)]
            n = counts[row["recording_id"]]
            s = math.sin(math.pi * row["frame_index"] / (n - 1))
            row["world_landmarks"] = arm_pose(10 + (peak - 10) * s)
        pq.write_table(pa.Table.from_pylist(f, schema=pq.read_schema(folder / "pose_frames.parquet")),
                       folder / "pose_frames.parquet")

    def test_shoulder_abduction_rows_get_arm_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, "shoulder_abduction", [150, 105])
            rows = pq.read_table(build_gold(root / "silver", root / "gold", run_id="g")["movement_features"]).to_pylist()
            self.assertEqual([r["label_correct"] for r in rows], [True, False] * 2)
            self.assertEqual([r["arm_moving_side"] for r in rows], ["right"] * 4)
            self.assertEqual([round(r["arm_peak_elevation_deg"]) for r in rows], [150, 105] * 2)
            self.assertTrue(all(r["is_usable"] for r in rows))

    def test_other_exercises_leave_arm_columns_null(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write(root, "standing_straight_leg_raise", [150])
            paths = build_gold(root / "silver", root / "gold", run_id="g")
            row = pq.read_table(paths["movement_features"]).to_pylist()[0]
            self.assertIsNone(row["arm_moving_side"])
            self.assertTrue(all(row[k] is None for k in ARM_FEATURES))
            units = dict(pq.read_table(paths["feature_dictionary"]).to_pylist() and
                         [(d["feature"], d["unit"]) for d in pq.read_table(paths["feature_dictionary"]).to_pylist()])
            self.assertEqual(units["arm_shoulder_hike_norm"], "torso lengths")


if __name__ == "__main__":
    unittest.main()
