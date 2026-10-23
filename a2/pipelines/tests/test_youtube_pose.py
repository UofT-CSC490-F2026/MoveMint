"""Pose mapping checks with deterministic detections and real schema validation."""

from contextlib import contextmanager
from fractions import Fraction
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

import numpy as np
import pyarrow.parquet as pq

from a2.pipelines.adapters.youtube_pose import YouTubePoseMapper, decode_video
from a2.pipelines.shared.config import PipelineConfig


def result(count=1):
    points = [SimpleNamespace(x=index / 100, y=index / 50, z=index / 10,
                              visibility=0.8, presence=0.9) for index in range(33)]
    return SimpleNamespace(pose_landmarks=[points] * count, pose_world_landmarks=[points] * count)


class YouTubePoseTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "example.mp4").write_bytes(b"test video")
        (self.root / "example.info.json").write_text('{"id":"example","ext":"mp4"}')
        self.model = self.root / "pose.task"
        self.model.write_bytes(b"test model")
        self.manifest = {"schema_version": 2, "clips": [{"clip_id": "cycle", "video_id": "example",
            "exercise_id": "sit_to_stand", "start_ms": 1000, "end_ms": 2000,
            "repetitions": [{"rep_id": "rep", "start_ms": 1100, "end_ms": 1900,
                             "status": "reviewed", "correct": False}]}]}
        self.calls = []

    def decoder(self, path):
        for index, time in enumerate((400, 700, 1000, 1300, 1600, 1900, 2200)):
            yield index, time, 300, np.zeros((100, 100, 3), dtype=np.uint8)

    @contextmanager
    def detector(self, model):
        def detect(rgb, time):
            self.calls.append(time)
            return result({1300: 0, 1600: 2}.get(time, 1))
        yield detect

    def mapper(self):
        return YouTubePoseMapper(self.manifest, self.root, self.model,
                                 decoder=self.decoder, detector_factory=self.detector)

    def test_offsets_repetitions_failed_frames_and_world_normalization(self):
        tables = self.mapper().map()
        recording = tables.recordings.to_pylist()[0]
        self.assertEqual(recording["frame_count"], 4)
        self.assertEqual(recording["duration_ms"], 1000)
        self.assertEqual(self.calls, [1000, 1300, 1600, 1900])
        rows = tables.pose_frames.to_pylist()
        self.assertEqual([row["timestamp_ms"] for row in rows], [0, 300, 600, 900])
        self.assertEqual([row["pose_detected"] for row in rows], [True, False, False, True])
        self.assertIsNone(rows[1]["world_landmarks"])
        self.assertIsNone(rows[2]["image_landmarks"])
        world = rows[0]["world_landmarks"]
        self.assertEqual(len(world), 33)
        for axis in ("x", "y", "z"):
            self.assertAlmostEqual(world[23][axis] + world[24][axis], 0, places=6)
        self.assertAlmostEqual(world[0]["visibility"], 0.8, places=6)
        rep = tables.rep_annotations.to_pylist()[0]
        self.assertFalse(rep["correct"])
        self.assertEqual((rep["start_frame"], rep["end_frame"]), (1, 3))
        self.assertEqual((rep["start_ms"], rep["end_ms"]), (100, 900))
        self.assertEqual((rep["label_source"], rep["reviewed"]), ("manual_review", True))
        self.assertTrue(all(row["hip_world_offset"] is None for row in rows))
        self.assertTrue(tables.pose_frames.schema.metadata[b"pose_model_version"].startswith(b"mediapipe_"))
        mapping = json.loads(tables.pose_frames.schema.metadata[b"clip_sources"])
        self.assertEqual(mapping["youtube:cycle"]["source_first_frame"], 2)
        self.assertEqual(mapping["youtube:cycle"]["source_start_ms"], 1000)

    def test_parquet_round_trip_and_refused_overwrite(self):
        mapper = self.mapper()
        config = PipelineConfig(input_uri=str(self.root), output_uri=str(self.root / "clean"))
        paths = mapper.write_parquet(config=config)
        self.assertEqual(pq.read_table(paths["pose_frames"]).num_rows, 4)
        with self.assertRaises(FileExistsError):
            mapper.write_parquet(config=config)

    def test_roi_is_remapped_to_full_image_coordinates(self):
        self.manifest["clips"][0]["roi"] = [0.5, 0, 1, 1]
        rows = self.mapper().map().pose_frames.to_pylist()
        self.assertAlmostEqual(rows[0]["image_landmarks"][0]["x"], 0.5)
        self.assertAlmostEqual(rows[0]["image_landmarks"][1]["z"], 0.05)

    def test_reviewer_fields_are_validated_and_recorded(self):
        clip = self.manifest["clips"][0]
        clip.update(camera_view="side", target_person={"position": "left"}, arm_strategy="crossed")
        tables = self.mapper().map()
        self.assertEqual(tables.recordings.to_pylist()[0]["camera_view"], "side")
        sources = json.loads(tables.recordings.schema.metadata[b"clip_sources"])
        self.assertEqual(sources["youtube:cycle"]["target_person"], {"position": "left"})
        for field, value, message in (("camera_view", "top", "camera_view"),
                                      ("target_person", {"position": "middle"}, "target_person"),
                                      ("target_person", {"box": [0.5, 0, 0.2, 1]}, "target_person")):
            with self.subTest(field=field, value=value):
                bad = dict(clip, **{field: value})
                self.manifest["clips"][0] = bad
                with self.assertRaisesRegex(ValueError, message):
                    self.mapper()
        self.manifest["clips"][0] = clip

    def test_unknown_correctness_and_unreviewed_reps_are_rejected(self):
        rep = self.manifest["clips"][0]["repetitions"][0]
        rep["correct"] = None
        with self.assertRaisesRegex(ValueError, "boolean correct"):
            self.mapper()
        rep["correct"] = True
        rep["status"] = "unreviewed"
        with self.assertRaisesRegex(ValueError, "reviewed"):
            self.mapper()

    def test_out_of_video_range_is_rejected(self):
        self.manifest["clips"][0]["end_ms"] = 3000
        with self.assertRaisesRegex(ValueError, "exceeds decoded video"):
            self.mapper().map()

    def test_clips_of_one_video_share_one_decode_and_convert_only_clip_frames(self):
        decodes, conversions, detectors = [], [], []

        def decoder(path):
            decodes.append(path)
            for index, time in enumerate((400, 700, 1000, 1300, 1600, 1900, 2200)):
                yield index, time, 300, lambda time=time: conversions.append(time) or np.zeros((100, 100, 3), dtype=np.uint8)

        @contextmanager
        def detector(model):
            calls = []
            detectors.append(calls)
            yield lambda rgb, time: calls.append(time) or result()

        overlap = dict(self.manifest["clips"][0], clip_id="overlap", start_ms=1300, end_ms=2200,
                       repetitions=[])
        self.manifest["clips"].append(overlap)
        tables = YouTubePoseMapper(self.manifest, self.root, self.model,
                                   decoder=decoder, detector_factory=detector).map()
        self.assertEqual(len(decodes), 1)
        self.assertEqual(conversions, [1000, 1300, 1600, 1900])
        self.assertEqual(detectors, [[1000, 1300, 1600, 1900], [1300, 1600, 1900]])
        self.assertEqual([row["frame_count"] for row in tables.recordings.to_pylist()], [4, 3])
        mapping = json.loads(tables.pose_frames.schema.metadata[b"clip_sources"])
        self.assertEqual(mapping["youtube:overlap"]["source_first_frame"], 3)

    def test_real_decoder_uses_variable_frame_presentation_times(self):
        import av

        path = self.root / "variable.mp4"
        with av.open(str(path), "w") as container:
            stream = container.add_stream("libx264", rate=10)
            stream.width = stream.height = 64
            stream.pix_fmt = "yuv420p"
            stream.time_base = Fraction(1, 1000)
            for time in (0, 100, 250, 400):
                frame = av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), dtype=np.uint8), format="rgb24")
                frame.pts = time
                frame.time_base = Fraction(1, 1000)
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        frames = list(decode_video(path))
        # The encoder can quantize PTS to its clock; compare against direct PTS,
        # not an assumed constant FPS reconstructed by our decoder.
        with av.open(str(path)) as container:
            expected = [round(frame.pts * frame.time_base * 1000) for frame in container.decode(video=0)]
        self.assertEqual([frame[1] for frame in frames], expected)
        self.assertEqual([frame[0] for frame in frames], [0, 1, 2, 3])
        self.assertTrue(all(frame[2] > 0 for frame in frames))


if __name__ == "__main__":
    unittest.main()
