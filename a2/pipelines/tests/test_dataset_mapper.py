"""Contract checks for the generic mapper, using a small synthetic adapter."""

from pathlib import Path
import sys
import tempfile
import unittest

import pyarrow.parquet as pq

PIPELINES = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINES))
from schema import SCHEMA_VERSION


from dataset_mapper import DatasetMapper


class SyntheticMapper(DatasetMapper):
    def map_recordings(self):
        yield {
            "recording_id": "test-r1", "exercise_id": "squat",
            "participant_id": "test-p1", "source_dataset": "test",
            "frame_count": 1, "duration_ms": 100,
        }

    def map_pose_frames(self, recordings):
        yield {
            "recording_id": recordings[0]["recording_id"],
            "frame_index": 0, "timestamp_ms": 0, "pose_detected": False,
        }

    def map_rep_annotations(self, recordings):
        return []


class DatasetMapperTests(unittest.TestCase):
    def test_interface_requires_implementations(self):
        with self.assertRaises(TypeError):
            DatasetMapper()

    def test_map_materializes_generators_and_empty_annotations(self):
        tables = SyntheticMapper(exercise_ids={"squat"}).map()
        self.assertEqual(tables.recordings.num_rows, 1)
        self.assertEqual(tables.pose_frames.num_rows, 1)
        self.assertEqual(tables.rep_annotations.num_rows, 0)
        self.assertIn("correct", tables.rep_annotations.schema.names)
        self.assertIsNone(tables.pose_frames.to_pylist()[0]["image_landmarks"])

    def test_write_and_refuse_overwrite(self):
        mapper = SyntheticMapper()
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "output"
            paths = mapper.write_parquet(output)
            expected = mapper.map()
            for name, path in paths.items():
                with self.subTest(table=name):
                    restored = pq.read_table(path)
                    self.assertTrue(restored.equals(getattr(expected, name)))
                    self.assertEqual(restored.schema.metadata[b"schema_version"], SCHEMA_VERSION.encode())
            original = Path(paths["recordings"]).read_bytes()
            with self.assertRaises(FileExistsError):
                mapper.write_parquet(output)
            self.assertEqual(Path(paths["recordings"]).read_bytes(), original)

    def test_invalid_output_is_not_written(self):
        class MissingFramesMapper(SyntheticMapper):
            def map_pose_frames(self, recordings):
                return []

        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "output"
            with self.assertRaisesRegex(ValueError, "missing original frames"):
                MissingFramesMapper().write_parquet(output)
            self.assertFalse(output.exists())

    def test_registry_is_checked(self):
        with self.assertRaisesRegex(ValueError, "exercise registry"):
            SyntheticMapper(exercise_ids={"other"}).map()


if __name__ == "__main__":
    unittest.main()
