"""Dataset filtering, frame-boundary conversion, labels and silver/gold integration."""

from contextlib import contextmanager
import csv
from pathlib import Path
import math
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pyarrow.fs as fs
import pyarrow.parquet as pq

from data_pipeline.adapters.rehab24 import REHAB24Mapper, inventory, load_annotations
from data_pipeline.exercise_gold import build_gold, measurements
from data_pipeline.rehab24 import run_pipeline, source_files
from data_pipeline.shared.config import PipelineConfig


def fixture(root, people=(7,)):
    """Two labelled reps per person per exercise. Gold tests need two people: a labelled
    dataset must hold one out as test (exercise_gold.exercise_splits)."""
    fields = ["video_id", "repetition_number", "exercise_id", "person_id", "first_frame",
              "last_frame", "cam17_orientation", "correctness"]
    with (root / "Segmentation.csv").open("w", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(fields)
        for exercise in (1, 4):
            for index, person in enumerate(people):
                video_id = f"PM_{index}0{exercise}"
                for rep, start, end, correct in ((1, 1, 20, 1), (2, 26, 60, 0)):
                    writer.writerow([video_id, rep, exercise, person, start, end, "front", correct])
                video = root / f"videos/Ex{exercise}/{video_id}-Camera17-30fps.mp4"
                video.parent.mkdir(parents=True, exist_ok=True)
                video.write_bytes(b"video")
    (root / "model.task").write_bytes(b"model")
    return root


def decoder(path):
    for index in range(60):
        timestamp = round(index * 1000 / 30)
        yield index, timestamp, round((index + 1) * 1000 / 30) - timestamp, lambda: np.zeros((20, 20, 3), np.uint8)


@contextmanager
def detector(model):
    def detect(rgb, timestamp):
        points = [SimpleNamespace(x=0., y=0., z=0., visibility=1., presence=1.) for _ in range(33)]
        for joint, x, y in ((11, -.2, -.5), (12, .2, -.5), (13, -.5, -.5), (14, .5, -.5),
                            (23, -.1, 0), (24, .1, 0), (25, -.1, .4), (26, .1, .4),
                            (27, -.1, .8), (28, .1, .8)):
            points[joint].x, points[joint].y = x, y
        # Supply an actual lateral leg movement so leg-specific gold has a plane to measure.
        movement = .1 * math.sin(math.pi * timestamp / 2000)
        points[26].x += movement
        points[28].x += 2 * movement
        count = 0 if timestamp == 167 else 1
        return SimpleNamespace(pose_landmarks=[points] * count, pose_world_landmarks=[points] * count)
    yield detect


def mapper(*args, **kwargs):
    return REHAB24Mapper(*args, **kwargs, decoder=decoder, detector_factory=detector)


class REHAB24Tests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = fixture(Path(temporary.name))

    def test_filtering_and_camera_views(self):
        other = self.root / "videos/Ex1/PM_001-Camera18-30fps.mp4"
        other.write_bytes(b"video")
        for name in ("CPM_124-Camera18-30fps-transposed.mp4", "PM_001-Camera17-30fps-transposed.mp4"):
            (other.parent / name).write_bytes(b"excluded")
        selected = inventory(self.root)
        self.assertEqual(len(selected), 3)
        self.assertEqual([s["camera_view"] for s in selected], ["front", "side", "front"])
        self.assertEqual(len(source_files(self.root)), 4)
        self.assertEqual({s["participant_id"] for s in selected}, {"rehab24:7"})

    def test_labels_full_timeline_world_coordinates_and_gold(self):
        self.root = fixture(Path(self.enterContext(tempfile.TemporaryDirectory())), people=(7, 8))
        m = mapper(self.root, self.root / "model.task")
        tables = m.map()
        reps = tables.rep_annotations.to_pylist()
        self.assertEqual([(r["start_frame"], r["end_frame"], r["correct"]) for r in reps],
                         [(0, 20, True), (25, 60, False)] * 4)
        self.assertTrue(all(r["label_source"] == "dataset" and r["reviewed"] is None for r in reps))
        frames = tables.pose_frames.to_pylist()
        self.assertEqual(len(frames), 240)
        self.assertFalse(frames[5]["pose_detected"])
        self.assertIsNone(frames[5]["world_landmarks"])
        self.assertEqual(len(frames[0]["world_landmarks"]), 33)
        self.assertAlmostEqual(frames[0]["world_landmarks"][23]["x"], -.1)
        silver = self.root / "silver"
        m.write_parquet(config=PipelineConfig(str(self.root), str(silver)))
        with self.assertRaises(FileExistsError):
            m.write_parquet(config=PipelineConfig(str(self.root), str(silver)))
        paths = build_gold(silver, self.root / "gold", run_id="test")
        features = pq.read_table(paths["movement_features"]).to_pylist()
        self.assertEqual(len(features), 8)
        self.assertEqual([f["label_correct"] for f in features], [True, False] * 4)
        arms = [f for f in features if f["exercise_id"] == "shoulder_abduction"]
        self.assertTrue(all(f["right_shoulder_max_deg"] > 70 for f in arms))
        self.assertTrue(all(f["is_usable"] for f in features))
        splits = pq.read_table(paths["participant_splits"]).to_pylist()
        # Each exercise holds one of the two people out as test.
        self.assertEqual(sorted((r["exercise_id"], r["split_role"]) for r in splits),
                         [("shoulder_abduction", "test"), ("shoulder_abduction", "train_pool"),
                          ("side_leg_raise", "test"), ("side_leg_raise", "train_pool")])

    def test_bad_labels_overlap_and_out_of_bounds_fail(self):
        path = self.root / "Segmentation.csv"
        original = path.read_text()
        for content in (original.replace(";20;front;1", ";20;front;2"),
                        original.replace(";26;60;", ";20;60;"),
                        original.replace(";1;20;", ";0;20;")):
            path.write_text(content)
            with self.assertRaises(ValueError):
                load_annotations(path)
        path.write_text(original.replace(";26;60;", ";26;61;"))
        with patch(__name__ + ".detector") as inference:
            with self.assertRaisesRegex(ValueError, "exceed"):
                REHAB24Mapper(self.root, self.root / "model.task", decoder=decoder,
                              detector_factory=inference).map()
            inference.assert_not_called()

    def test_arm_gold_uses_visible_upper_body_without_requiring_legs(self):
        frames = mapper(self.root, self.root / "model.task").map().pose_frames.to_pylist()[:20]
        for frame in frames:
            if frame["world_landmarks"]:
                frame["world_landmarks"] = [p for p in frame["world_landmarks"] if p["joint_id"] < 25]
        values, fraction, reason = measurements(frames, "shoulder_abduction")
        self.assertIsNone(reason)
        self.assertGreater(fraction, .8)
        self.assertIsNone(values["median_shank_length_m"])
        self.assertIsNotNone(values["right_shoulder_max_deg"])
        for frame in frames:
            for point in frame["world_landmarks"] or ():
                if point["joint_id"] == 14:
                    point["visibility"] = .1
        self.assertEqual(measurements(frames, "shoulder_abduction")[2], "missing_required_joints")

    def test_s3_staging_filters_before_download_and_keeps_uris(self):
        (self.root / "videos/Ex1/PM_001-Camera18-30fps-transposed.mp4").write_bytes(b"skip")
        def resolve(uri):
            return fs.LocalFileSystem(), str(self.root) if uri.startswith("s3://") else str(uri)
        output = self.root / "output"
        with patch("data_pipeline.rehab24.resolve_filesystem", side_effect=resolve), \
             patch("data_pipeline.rehab24.REHAB24Mapper", side_effect=mapper):
            paths = run_pipeline(PipelineConfig("s3://raw/datasets/REHAB24/v1", str(output)), model=self.root / "model.task")
        recordings = pq.read_table(paths["recordings"]).to_pylist()
        self.assertEqual(len(recordings), 2)
        self.assertTrue(all(r["video_uri"].startswith("s3://raw/datasets/REHAB24/v1/videos/Ex") for r in recordings))


if __name__ == "__main__":
    unittest.main()
