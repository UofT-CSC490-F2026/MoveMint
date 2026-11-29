"""Exercise gold: metric geometry, unlabelled trials, source labels and identity splits."""

from pathlib import Path
import tempfile
import unittest

import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.exercise_gold import build_gold, measurements
from data_pipeline.tests.gold_fixtures import pose, write_silver


class ExerciseGoldTests(unittest.TestCase):
    def frames(self):
        return [{"frame_index": i, "timestamp_ms": i * 100, "pose_detected": True,
                 "world_landmarks": pose(0, 0), "hip_world_offset": {"x": i * .01, "y": 0, "z": 2}}
                for i in range(10)]

    def test_global_pelvis_translation_survives_hip_centring(self):
        values, coverage, reason = measurements(self.frames())
        self.assertEqual(coverage, 1)
        self.assertIsNone(reason)
        self.assertAlmostEqual(values["left_knee_min_deg"], 180)
        self.assertAlmostEqual(values["pelvis_path_xz_m"], .09)
        self.assertAlmostEqual(values["pelvis_mean_speed_xz_m_s"], .1)
        self.assertGreater(values["pelvis_sway_ml_std_m"], 0)

    def test_sway_path_does_not_bridge_missing_frames(self):
        frames = self.frames()
        frames[4]["pose_detected"] = False
        frames[4]["world_landmarks"] = None
        values, coverage, reason = measurements(frames)
        self.assertAlmostEqual(values["pelvis_path_xz_m"], .07)
        self.assertEqual(coverage, .9)
        self.assertIsNone(reason)

    def test_missing_joints_and_wrong_units_are_flagged(self):
        frames = self.frames()
        for f in frames:
            for p in f["world_landmarks"]:
                for a in "xyz":
                    p[a] *= 100
        self.assertEqual(measurements(frames)[2], "implausible_bone_scale")
        for f in frames:
            f["world_landmarks"] = []
        self.assertEqual(measurements(frames)[2], "missing_required_joints")

    def test_balance_has_null_labels_rep_index_and_exercise_scoped_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for exercise in ("single_leg_balance", "tandem_stance"):
                folder = write_silver(root / "silver", exercise, n_participants=1, reps=1, prefix="kinecal")
                r = pq.read_table(folder / "recordings.parquet")
                r = r.set_column(r.schema.get_field_index("exercise_id"), r.schema.field("exercise_id"), pa.array([exercise]))
                r = r.set_column(r.schema.get_field_index("recording_id"), r.schema.field("recording_id"), pa.array([exercise + ":r1"]))
                pq.write_table(r, folder / "recordings.parquet")
                f = pq.read_table(folder / "pose_frames.parquet")
                f = f.set_column(f.schema.get_field_index("recording_id"), f.schema.field("recording_id"), pa.array([exercise + ":r1"] * f.num_rows))
                pq.write_table(f, folder / "pose_frames.parquet")
                a = pq.read_table(folder / "rep_annotations.parquet")
                pq.write_table(a.slice(0, 0), folder / "rep_annotations.parquet")
            paths = build_gold(root / "silver", root / "gold", run_id="exercise-gold-test")
            rows = pq.read_table(paths["movement_features"]).to_pylist()
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(r["label_correct"] is None and r["rep_index"] is None for r in rows))
            splits = pq.read_table(paths["participant_splits"]).to_pylist()
            self.assertEqual(len(splits), 2)
            self.assertEqual({r["exercise_id"] for r in splits}, {"single_leg_balance", "tandem_stance"})

    def test_leg_raise_retains_both_source_labels_and_does_not_use_sts_features(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = write_silver(root / "silver", "ui_prmd_leg", n_participants=3, reps=2)
            r = pq.read_table(folder / "recordings.parquet")
            r = r.set_column(r.schema.get_field_index("exercise_id"), r.schema.field("exercise_id"),
                             pa.array(["standing_straight_leg_raise"] * r.num_rows))
            pq.write_table(r, folder / "recordings.parquet")
            paths = build_gold(root / "silver", root / "gold", run_id="exercise-gold-test")
            table = pq.read_table(paths["movement_features"])
            self.assertEqual(table["label_correct"].to_pylist(), [True, False] * 3)
            self.assertNotIn("rise_duration_ms", table.column_names)


if __name__ == "__main__":
    unittest.main()
