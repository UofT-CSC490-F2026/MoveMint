"""Contract checks for the generic mapper, using a small synthetic adapter."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import pyarrow.fs as fs
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from data_pipeline.shared.schema import SCHEMA_VERSION


from data_pipeline.shared.dataset_mapper import ClinicalDatasetMapper
from data_pipeline.shared.config import PipelineConfig


class SyntheticMapper(ClinicalDatasetMapper):
    dataset_name = "test"

    def map_recordings(self):
        yield {
            "recording_id": "test-r1", "exercise_id": "sit_to_stand",
            "participant_id": "test-p1", "source_dataset": self.dataset_name,
            "frame_count": 1, "duration_ms": 100,
        }

    def map_pose_frames(self, recordings):
        yield {
            "recording_id": recordings[0]["recording_id"],
            "frame_index": 0, "timestamp_ms": 0, "pose_detected": False,
        }

    def map_rep_annotations(self, recordings):
        return []

    def parquet_metadata(self):
        return {"source_dataset": self.dataset_name, "sensor": "synthetic",
                "pose_model_version": "synthetic_v1", "landmark_mapping": "none",
                "world_origin": "per-frame measured hip midpoint (23,24)",
                "timestamp_source": "derived_fixed_rate", "nominal_fps": "10",
                "segmentation": "none"}


class ClinicalDatasetMapperTests(unittest.TestCase):
    def test_required_metadata_enforced(self):
        base = SyntheticMapper().parquet_metadata()
        for key, value in [("sensor", None), ("timestamp_source", "guessed"),
                           ("segmentation", "guessed"), ("nominal_fps", None)]:
            with self.subTest(key=key):
                class BadMetadata(SyntheticMapper):
                    def parquet_metadata(self, key=key, value=value):
                        metadata = dict(base)
                        if value is None:
                            del metadata[key]
                        else:
                            metadata[key] = value
                        return metadata
                with self.assertRaisesRegex(ValueError, f"metadata\\.{key}"):
                    BadMetadata().map()

    def test_unknown_exercise_refused_by_default(self):
        class Hyphenated(SyntheticMapper):
            def map_recordings(self):
                for row in super().map_recordings():
                    yield dict(row, exercise_id="sit-to-stand")
        with self.assertRaisesRegex(ValueError, "exercise registry"):
            Hyphenated().map()

    def test_manual_review_requires_reviewed(self):
        class Reviewed(SyntheticMapper):
            def map_pose_frames(self, recordings):
                yield {"recording_id": "test-r1", "frame_index": 0, "timestamp_ms": 0,
                       "pose_detected": False}
            def map_rep_annotations(self, recordings):
                yield {"recording_id": "test-r1", "correct": True, "rep_index": 0,
                       "start_frame": 0, "end_frame": 1, "start_ms": 0, "end_ms": 100,
                       "label_source": "manual_review"}
        with self.assertRaisesRegex(ValueError, "reviewed"):
            Reviewed().map()

    def test_interface_requires_implementations(self):
        with self.assertRaises(TypeError):
            ClinicalDatasetMapper()

    def test_interface_requires_dataset_name(self):
        class UnnamedMapper(ClinicalDatasetMapper):
            map_recordings = SyntheticMapper.map_recordings
            map_pose_frames = SyntheticMapper.map_pose_frames
            map_rep_annotations = SyntheticMapper.map_rep_annotations

        with self.assertRaisesRegex(TypeError, "dataset_name"):
            UnnamedMapper()

    def test_dataset_name_must_be_nonempty_string(self):
        for name in (None, 123, "", "   "):
            with self.subTest(name=name):
                class InvalidNameMapper(SyntheticMapper):
                    dataset_name = name

                with self.assertRaisesRegex(ValueError, "dataset_name"):
                    InvalidNameMapper()

    def test_map_materializes_generators_and_empty_annotations(self):
        tables = SyntheticMapper(exercise_ids={"sit_to_stand"}).map()
        self.assertEqual(tables.recordings.num_rows, 1)
        self.assertEqual(tables.pose_frames.num_rows, 1)
        self.assertEqual(tables.rep_annotations.num_rows, 0)
        self.assertIn("correct", tables.rep_annotations.schema.names)
        self.assertIsNone(tables.pose_frames.to_pylist()[0]["image_landmarks"])

    def test_write_and_refuse_overwrite(self):
        mapper = SyntheticMapper()
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "output"
            config = PipelineConfig(input_uri=root, output_uri=str(output))
            paths = mapper.write_parquet(config=config)
            expected = mapper.map()
            for name, path in paths.items():
                with self.subTest(table=name):
                    self.assertEqual(Path(path), output / mapper.dataset_name / f"{name}.parquet")
                    restored = pq.read_table(path)
                    self.assertTrue(restored.equals(getattr(expected, name)))
                    self.assertEqual(restored.schema.metadata[b"schema_version"], SCHEMA_VERSION.encode())
            original = Path(paths["recordings"]).read_bytes()
            with self.assertRaises(FileExistsError):
                mapper.write_parquet(config=config)
            self.assertEqual(Path(paths["recordings"]).read_bytes(), original)

    def test_invalid_output_is_not_written(self):
        class MissingFramesMapper(SyntheticMapper):
            def map_pose_frames(self, recordings):
                return []

        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "output"
            config = PipelineConfig(input_uri=root, output_uri=str(output))
            with self.assertRaisesRegex(ValueError, "missing original frames"):
                MissingFramesMapper().write_parquet(config=config)
            self.assertFalse(output.exists())

    def test_writer_loads_config_by_default(self):
        with tempfile.TemporaryDirectory() as root:
            config = PipelineConfig(input_uri=root, output_uri=root)
            with patch("data_pipeline.shared.dataset_mapper.PipelineConfig.load", return_value=config) as load:
                paths = SyntheticMapper().write_parquet()
            load.assert_called_once_with()
            self.assertEqual(Path(paths["recordings"]), Path(root) / "test" / "recordings.parquet")

    def test_cloud_uri_and_injected_filesystem_paths(self):
        with tempfile.TemporaryDirectory() as root:
            filesystem = fs.SubTreeFileSystem(root, fs.LocalFileSystem())
            config = PipelineConfig(input_uri=root, output_uri="s3://bucket/silver")
            with patch("data_pipeline.shared.dataset_mapper.resolve_filesystem",
                       return_value=(filesystem, "silver")) as resolve:
                paths = SyntheticMapper().write_parquet(config=config)
            resolve.assert_called_once_with(config.output_uri, None)
            self.assertEqual(paths["recordings"], "silver/test/recordings.parquet")
            self.assertTrue((Path(root) / paths["recordings"]).is_file())

            native_config = PipelineConfig(input_uri=root, output_uri="native")
            paths = SyntheticMapper().write_parquet(config=native_config, filesystem=filesystem)
            self.assertEqual(paths["recordings"], "native/test/recordings.parquet")
            self.assertTrue((Path(root) / paths["recordings"]).is_file())

    def test_s3_writer_does_not_require_ancestor_directory_marker_permissions(self):
        filesystem = MagicMock(spec=fs.S3FileSystem)
        filesystem.get_file_info.return_value.type = fs.FileType.NotFound
        output = "bucket/runs/run/attempts/uuid"
        with patch("data_pipeline.shared.dataset_mapper.pq.write_table") as write:
            paths = SyntheticMapper().write_parquet(config=PipelineConfig(input_uri="unused", output_uri=output),
                                                     filesystem=filesystem)
        filesystem.create_dir.assert_not_called()
        self.assertEqual(write.call_count, 3)
        self.assertTrue(all(path.startswith(output + "/test/") for path in paths.values()))

    def test_dataset_name_cannot_escape_output_directory(self):
        for name in ("../escape", "nested/name", "nested\\name", "/absolute", "C:\\absolute", ".", ".."):
            with self.subTest(name=name):
                class UnsafeNameMapper(SyntheticMapper):
                    dataset_name = name

                with self.assertRaisesRegex(ValueError, "folder name"):
                    UnsafeNameMapper().write_parquet()

    def test_registry_is_checked(self):
        with self.assertRaisesRegex(ValueError, "exercise registry"):
            SyntheticMapper(exercise_ids={"other"}).map()


if __name__ == "__main__":
    unittest.main()
