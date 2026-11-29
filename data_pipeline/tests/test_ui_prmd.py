"""Geometry, ingestion, provenance, and filesystem integration checks."""

from pathlib import Path
import math
import sys
import tempfile
import unittest

import pyarrow.fs as fs
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from data_pipeline.shared.coordinates import kinect_world_to_mediapipe, normalize_world_landmarks, ui_prmd_world_positions
from data_pipeline.adapters.ui_prmd import UIPRMDMapper
from data_pipeline.shared.config import PipelineConfig
from data_pipeline.clinical import main as clinical_main


class GeometryTests(unittest.TestCase):
    def test_metric_axes_and_hip_origin(self):
        joints = {12: (100, 200, 300), 16: (300, 200, 300), 13: (100, 600, 500)}
        points = kinect_world_to_mediapipe(joints, source_unit="mm")
        by_id = {p["joint_id"]: p for p in points}
        self.assertAlmostEqual(by_id[23]["x"], 0.1)
        self.assertAlmostEqual(by_id[24]["x"], -0.1)
        self.assertAlmostEqual(by_id[25]["y"], -0.4)
        self.assertAlmostEqual(by_id[25]["z"], 0.2)
        self.assertIsNone(by_id[25]["visibility"])
        for centered, original in zip(normalize_world_landmarks(points), points):
            for axis in ("x", "y", "z"):
                self.assertAlmostEqual(centered[axis], original[axis])

    def test_missing_hips_and_nonfinite_joints(self):
        self.assertIsNone(kinect_world_to_mediapipe({12: (0, 0, 0)}))
        points = kinect_world_to_mediapipe({12: (0, 0, 0), 16: (1, 0, 0),
                                          13: (math.nan, 0, 0)})
        self.assertEqual([p["joint_id"] for p in points], [23, 24])
        self.assertIsNone(kinect_world_to_mediapipe({12: (math.nan, 0, 0), 16: (1, 0, 0)}))

    def test_parent_rotation_moves_child_not_parent(self):
        offsets = [(0, 0, 0)] * 22
        angles = [(0, 0, 0)] * 22
        offsets[0] = (10, 20, 30)
        offsets[1] = (1, 0, 0)
        offsets[2] = (1, 0, 0)
        angles[0] = (0, 0, 90)
        angles[1] = (0, 0, 90)
        world = ui_prmd_world_positions(offsets, angles)
        self.assertEqual(world[0], (10, 20, 30))
        for actual, expected in zip(world[1], (10, 21, 30)):
            self.assertAlmostEqual(actual, expected)
        for actual, expected in zip(world[2], (9, 21, 30)):
            self.assertAlmostEqual(actual, expected)

    def test_noncommuting_zxy_rotation(self):
        offsets = [(0, 0, 0)] * 22
        angles = [(0, 0, 0)] * 22
        offsets[1] = (1, 0, 0)
        angles[0] = (90, 90, 90)
        world = ui_prmd_world_positions(offsets, angles)
        # Rz(90) @ Rx(90) @ Ry(90) maps x to -x; the old Ry @ Rx @ Rz order left it at +x.
        for actual, expected in zip(world[1], (-1, 0, 0)):
            self.assertAlmostEqual(actual, expected)


class AdapterTests(unittest.TestCase):
    def test_leg_raise_selects_m06_and_preserves_supplied_labels(self):
        with tempfile.TemporaryDirectory() as root:
            self.fixture(root, "m05_s01_e01")
            self.fixture(root, "m06_s01_e01")
            self.fixture(root, "m06_s01_e02_inc")
            mapper = UIPRMDMapper(root, segmented=True, exercise_id="standing_straight_leg_raise")
            tables = mapper.map()
            self.assertEqual(tables.recordings.column("exercise_id").to_pylist(),
                             ["standing_straight_leg_raise"] * 2)
            self.assertEqual(tables.recordings.column("participant_id").to_pylist(), ["ui-prmd:s01"] * 2)
            self.assertEqual(tables.rep_annotations.column("correct").to_pylist(), [True, False])
            self.assertEqual(tables.rep_annotations.column("label_source").to_pylist(), ["dataset"] * 2)
            self.assertEqual(mapper.dataset_name, "ui_prmd_standing_straight_leg_raise")
            self.assertEqual(tables.pose_frames.num_rows, 6)
            self.assertEqual(clinical_main([root, "--exercise", "standing_straight_leg_raise",
                                           "--segmented", "--source-unit", "cm", "--env-only",
                                           "--output", str(Path(root) / "out")]), 0)
            written = pq.read_table(Path(root) / "out" / mapper.dataset_name / "rep_annotations.parquet")
            self.assertEqual(written.column("correct").to_pylist(), [True, False])
            with self.assertRaisesRegex(ValueError, "exercise_id"):
                UIPRMDMapper(root, exercise_id="unknown")

    def test_shoulder_abduction_selects_m07_only(self):
        with tempfile.TemporaryDirectory() as root:
            self.fixture(root, "m06_s01_e01")
            self.fixture(root, "m07_s02_e01")
            self.fixture(root, "m07_s02_e01_inc")
            mapper = UIPRMDMapper(root, segmented=True, exercise_id="shoulder_abduction")
            tables = mapper.map()
            self.assertEqual(tables.recordings.column("exercise_id").to_pylist(),
                             ["shoulder_abduction"] * 2)
            self.assertEqual(tables.recordings.column("participant_id").to_pylist(), ["ui-prmd:s02"] * 2)
            self.assertEqual(tables.rep_annotations.column("correct").to_pylist(), [True, False])
            self.assertEqual(mapper.dataset_name, "ui_prmd_shoulder_abduction")
            self.assertEqual(clinical_main([root, "--exercise", "shoulder_abduction",
                                           "--segmented", "--source-unit", "cm", "--env-only",
                                           "--output", str(Path(root) / "out")]), 0)
            self.assertTrue((Path(root) / "out" / mapper.dataset_name / "pose_frames.parquet").is_file())

    def test_full_leg_raise_has_no_guessed_repetitions(self):
        with tempfile.TemporaryDirectory() as root:
            self.fixture(root, "m06_s01")
            tables = UIPRMDMapper(root, exercise_id="standing_straight_leg_raise").map()
            self.assertEqual(tables.recordings.num_rows, 1)
            self.assertEqual(tables.rep_annotations.num_rows, 0)
            self.assertEqual(tables.rep_annotations.schema.metadata[b"segmentation"], b"none")

    def fixture(self, root, stem="m05_s01", frames=3):
        kinect = Path(root) / "Movements" / "Kinect"
        offsets = [(0, 0, 0)] * 22
        offsets[14] = (10, 0, 0)
        offsets[18] = (-10, 0, 0)
        offsets[15] = (0, -40, 0)
        offsets[19] = (0, -40, 0)
        for kind, data in (("positions", offsets), ("angles", [(0, 0, 0)] * 22)):
            directory = kinect / kind.capitalize()
            directory.mkdir(parents=True, exist_ok=True)
            suffix = "_inc" if stem.endswith("_inc") else ""
            name = stem.removesuffix("_inc") + f"_{kind}{suffix}.txt"
            line = " ".join(str(value) for joint in data for value in joint)
            (directory / name).write_text((line + "\n") * frames)
        return kinect

    def test_full_sequence_and_uri_write(self):
        with tempfile.TemporaryDirectory() as root:
            self.fixture(root)
            self.fixture(root, "m01_s01")
            mapper = UIPRMDMapper(root)
            tables = mapper.map()
            self.assertEqual(tables.recordings.num_rows, 1)
            self.assertEqual(tables.rep_annotations.num_rows, 0)
            self.assertEqual([p["timestamp_ms"] for p in tables.pose_frames.to_pylist()], [0, 33, 67])
            frame = tables.pose_frames.to_pylist()[0]
            self.assertEqual(len(frame["world_landmarks"]), 12)
            self.assertIsNone(frame["image_landmarks"])
            knee = next(p for p in frame["world_landmarks"] if p["joint_id"] == 25)
            self.assertAlmostEqual(knee["y"], 0.4)
            config = PipelineConfig(input_uri=root, output_uri=(Path(root) / "out").as_uri())
            outputs = mapper.write_parquet(config=config)
            self.assertEqual(Path(outputs["recordings"]),
                             Path(root) / "out" / mapper.dataset_name / "recordings.parquet")
            restored = pq.read_table(outputs["pose_frames"])
            self.assertEqual(restored.schema.metadata[b"world_unit"], b"m")
            self.assertEqual(restored.schema.metadata[b"schema_version"], b"3")
            self.assertEqual(restored.schema.metadata[b"segmentation"], b"none")
            offsets = restored.column("hip_world_offset").to_pylist()
            self.assertTrue(all(offset is not None for offset in offsets))
            with self.assertRaises(FileExistsError):
                mapper.write_parquet(config=config)

    def test_segmented_incorrect_and_generic_filesystem(self):
        with tempfile.TemporaryDirectory() as root:
            self.fixture(root)
            self.fixture(root, "m05_s01_e03_inc")
            mapper = UIPRMDMapper(root, segmented=True, filesystem=fs.LocalFileSystem())
            annotation = mapper.map().rep_annotations.to_pylist()[0]
            self.assertFalse(annotation["correct"])
            self.assertEqual(annotation["rep_index"], 0)
            self.assertEqual(annotation["end_frame"], 3)
            self.assertEqual(annotation["end_ms"], 100)
            self.assertEqual((annotation["label_source"], annotation["reviewed"]), ("dataset", None))

    def test_malformed_or_misaligned_input_refused(self):
        with tempfile.TemporaryDirectory() as root:
            kinect = self.fixture(root)
            angles = kinect / "Angles" / "m05_s01_angles.txt"
            angles.write_text("0 1 2\n")
            with self.assertRaisesRegex(ValueError, "expected 66"):
                UIPRMDMapper(root).map()
            self.fixture(root)
            angles.write_text(angles.read_text().splitlines()[0] + "\n")
            with self.assertRaisesRegex(ValueError, "frame counts differ"):
                UIPRMDMapper(root).map()


if __name__ == "__main__":
    unittest.main()
