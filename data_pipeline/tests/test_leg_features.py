"""Side-leg geometry, camera rotation, confidence and gold integration."""

import math
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.shared.leg_features import LEG_FEATURES, LEGS, leg_measurements
from data_pipeline.exercise_gold import build_gold
from data_pipeline.tests.test_arm_features import arm_pose, rotate
from data_pipeline.tests.gold_fixtures import write_silver

DOWN, UP, FORWARD = np.array((0., 1., 0.)), np.array((0., -1., 0.)), np.array((0., 0., -1.))


def leg_pose(elevation, *, side="right", knee_bend=0., forward=0., hike=0., lean=0., yaw=0.):
    points = {p["joint_id"]: np.array([p[a] for a in "xyz"]) for p in arm_pose(0)}
    for s, (hip, knee, ankle, _) in LEGS.items():
        if s == side:
            outward = np.array((-1., 0., 0.)) if s == "right" else np.array((1., 0., 0.))
            out = math.cos(math.radians(forward)) * outward + math.sin(math.radians(forward)) * FORWARD
            thigh = math.cos(math.radians(elevation)) * DOWN + math.sin(math.radians(elevation)) * out
            shank = rotate(thigh, np.cross(thigh, -FORWARD), knee_bend)
            points[hip] = points[hip] + hike * UP
        else:
            thigh = shank = DOWN
        points[knee] = points[hip] + .4 * thigh
        points[ankle] = points[knee] + .4 * shank
    centre = (points[23] + points[24]) / 2
    if lean:
        for j in (11, 12, 13, 14, 15, 16):
            points[j] = centre + rotate(points[j] - centre, FORWARD, lean)
    if yaw:
        points = {j: rotate(v, UP, yaw) for j, v in points.items()}
    centre = (points[23] + points[24]) / 2
    return [{"joint_id": j, **dict(zip("xyz", v - centre)), "visibility": 1., "presence": 1.}
            for j, v in sorted(points.items())]


def rep(peak=40., side="right", n=60, **faults):
    frames = []
    for i in range(n):
        w = math.sin(math.pi * max(0, i - 3) / (n - 4))
        scaled = {k: v if k == "yaw" else v * w for k, v in faults.items()}
        frames.append({"recording_id": "leg:r1", "frame_index": i, "timestamp_ms": i * 33,
                       "pose_detected": True, "world_landmarks": leg_pose(3 + (peak - 3) * w, side=side, **scaled),
                       "hip_world_offset": None})
    return frames


class LegFeatureTests(unittest.TestCase):
    def test_each_moving_side_and_its_straight_leg(self):
        for side in LEGS:
            values, found, coverage = leg_measurements(rep(side=side))
            self.assertEqual((found, coverage), (side, 1))
            self.assertAlmostEqual(values["leg_peak_abduction_deg"], 40, delta=1)
            self.assertAlmostEqual(values["leg_knee_min_deg"], 180, delta=.1)
            self.assertAlmostEqual(values["leg_forward_deg"], 0, delta=.1)

    def test_forward_knee_hike_and_lean_measurements(self):
        values, _, _ = leg_measurements(rep(knee_bend=30, forward=30, hike=.03, lean=10))
        self.assertAlmostEqual(values["leg_knee_min_deg"], 150, delta=1)
        self.assertAlmostEqual(values["leg_forward_deg"], 30, delta=3)
        self.assertGreater(values["leg_hip_hike_norm"], .04)
        self.assertAlmostEqual(values["leg_trunk_side_lean_deg"], 10, delta=1)

    def test_camera_yaw_does_not_change_body_relative_measurements(self):
        before, _, _ = leg_measurements(rep(forward=20))
        after, _, _ = leg_measurements(rep(forward=20, yaw=65))
        for name in LEG_FEATURES:
            self.assertAlmostEqual(before[name], after[name], delta=1e-5)

    def test_one_spike_and_low_confidence(self):
        frames = rep()
        frames[8]["world_landmarks"] = leg_pose(85)
        self.assertAlmostEqual(leg_measurements(frames)[0]["leg_peak_abduction_deg"], 40, delta=1)
        for frame in frames:
            for point in frame["world_landmarks"]:
                if point["joint_id"] == 28:
                    point["visibility"] = .1
        values, side, fraction = leg_measurements(frames)
        self.assertIsNone(side)
        self.assertEqual(fraction, 0)
        self.assertTrue(all(v is None for v in values.values()))

    def test_gold_keeps_leg_labels_and_arm_fields_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # Two people: a labelled dataset needs one held out as test (exercise_gold.exercise_splits).
            folder = write_silver(root / "silver", "rehab24", n_participants=2, reps=2)
            (root / "silver/source.json").write_text('{"source":"accepted snapshot"}')
            recordings = pq.read_table(folder / "recordings.parquet")
            recordings = recordings.set_column(recordings.schema.get_field_index("exercise_id"),
                                                recordings.schema.field("exercise_id"), pa.array(["side_leg_raise"] * recordings.num_rows))
            pq.write_table(recordings, folder / "recordings.parquet")
            frames = pq.read_table(folder / "pose_frames.parquet")
            rows = frames.to_pylist()
            for row in rows:
                row["world_landmarks"] = leg_pose(5 + 35 * math.sin(math.pi * row["frame_index"] / 39))
            pq.write_table(pa.Table.from_pylist(rows, schema=frames.schema), folder / "pose_frames.parquet")
            features = pq.read_table(build_gold(root / "silver", root / "gold", run_id="leg-test")["movement_features"]).to_pylist()
            self.assertEqual([r["label_correct"] for r in features], [True, False] * 2)
            self.assertTrue(all(r["leg_moving_side"] == "right" and r["arm_moving_side"] is None for r in features))
            self.assertTrue(all(r["is_usable"] for r in features))
