"""Frontend session pipeline: contract, silver cleaning, calibration, segmentation and inference gold."""

import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from data_pipeline.adapters.frontend import FrontendSessionMapper, clean_frames, validate_payload
from data_pipeline.frontend import land_payload, main, run_gold, run_silver
from data_pipeline.gold import run_gold as run_training_gold
from data_pipeline.shared.calibration import apply_rotation, calibrate, reject_implausible, rotation_between
from data_pipeline.shared.config import FrontendConfig, GoldConfig, PROJECT_ROOT, PipelineConfig
from data_pipeline.shared.features import REQUIRED_JOINTS
from data_pipeline.shared.gold_schema import LABEL_COLUMNS, REP_FEATURES_SCHEMA, SESSION_REP_FEATURES_SCHEMA
from data_pipeline.shared.rep_screen import NOT_IN_PLACE, aspect_ratio, stays_in_place
from data_pipeline.shared.segmentation import segment_frames, segment_reps, standing_threshold
from data_pipeline.tests.frontend_fixtures import session_payload
from data_pipeline.tests.gold_fixtures import write_silver


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def silver_frames(payload):
    frames, _ = clean_frames("frontend:test", payload["frames"])
    return frames


class PayloadContractTests(unittest.TestCase):
    def setUp(self):
        self.payload = session_payload(1)

    def assertRejected(self, change, message):
        payload = copy.deepcopy(self.payload)
        change(payload)
        with self.assertRaisesRegex(ValueError, message):
            validate_payload(payload)

    def test_valid_payload(self):
        validate_payload(self.payload)

    def test_rejections(self):
        self.assertRejected(lambda p: p.update(payload_version="2"), "payload_version")
        self.assertRejected(lambda p: p.update(participant_id="jane doe@x.com"), "participant_id")
        self.assertRejected(lambda p: p.update(exercise_id="squat"), "exercise_id")
        self.assertRejected(lambda p: p.update(camera_view="top"), "camera_view")
        self.assertRejected(lambda p: p.update(captured_at="2026-10-23T14:00:00"), "timezone")
        self.assertRejected(lambda p: p["frames"][0]["world"].pop(), "33 landmarks")
        self.assertRejected(lambda p: p["frames"][0]["world"][0].__setitem__(3, 1.5), "between 0 and 1")
        self.assertRejected(lambda p: p["frames"][0].update(t_ms=-1), "t_ms")
        self.assertRejected(lambda p: p.update(calibration={"start_ms": 5, "end_ms": 5}), "calibration")
        self.assertRejected(lambda p: p["client"].pop("model"), "client.model")


class SilverTests(unittest.TestCase):
    def test_cleaning_drops_duplicates_and_ambiguous_poses(self):
        payload = session_payload(1, duplicate_every=10, multi_pose_every=7)
        payload["frames"][3]["world"][23][0] = None  # JSON null for a NaN hip
        frames, stats = clean_frames("frontend:test", payload["frames"])
        times = [frame["timestamp_ms"] for frame in frames]
        self.assertEqual(times, sorted(set(times)))
        self.assertEqual([frame["frame_index"] for frame in frames], list(range(len(frames))))
        self.assertGreater(stats["frames_dropped_duplicate_time"], 0)
        self.assertEqual(len(frames) + stats["frames_dropped_duplicate_time"], stats["frames_received"])
        undetected = [frame for frame in frames if not frame["pose_detected"]]
        self.assertEqual(len(undetected), stats["frames_multi_or_no_pose"] + stats["frames_incomplete_landmarks"])
        self.assertTrue(all(f["world_landmarks"] is None and f["image_landmarks"] is None for f in undetected))
        self.assertFalse(frames[3]["pose_detected"])

    def test_world_landmarks_are_hip_centred(self):
        payload = session_payload(1)
        for point in payload["frames"][0]["world"]:
            point[0] += 0.3  # the detector's origin is near, not exactly at, the hips
        world = {p["joint_id"]: p for p in silver_frames(payload)[0]["world_landmarks"]}
        self.assertAlmostEqual((world[23]["x"] + world[24]["x"]) / 2, 0.0, places=6)

    def test_mapper_tables_and_metadata(self):
        tables = FrontendSessionMapper([session_payload(1), session_payload(1, session_id="sess-0002")]).map()
        self.assertEqual(tables.recordings.num_rows, 2)
        self.assertEqual(tables.rep_annotations.num_rows, 0)
        metadata = tables.pose_frames.schema.metadata
        self.assertEqual(metadata[b"segmentation"], b"none")
        self.assertEqual(metadata[b"pose_model_version"], b"tasks_vision_0.10.21|pose_landmarker_full")
        sources = json.loads(metadata[b"session_sources"])
        self.assertEqual(len(sources), 2)
        self.assertEqual(next(iter(sources.values()))["calibration"], {"start_ms": 0, "end_ms": 3000})
        self.assertTrue(all(pid.startswith("frontend:") for pid in tables.recordings["participant_id"].to_pylist()))

    def test_mapper_rejects_duplicates_and_mixed_models(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            FrontendSessionMapper([session_payload(1), session_payload(1)])
        other = session_payload(1, session_id="sess-0002")
        other["client"]["model"] = "pose_landmarker_lite"
        with self.assertRaisesRegex(ValueError, "mix pose model versions"):
            FrontendSessionMapper([session_payload(1), other])


class CalibrationTests(unittest.TestCase):
    def test_rotation_between(self):
        rotation = rotation_between((0, -1, 1), (0, -1, 0))
        np.testing.assert_allclose(rotation @ (np.array((0, -1, 1)) / np.sqrt(2)), (0, -1, 0), atol=1e-12)
        np.testing.assert_allclose(rotation @ rotation.T, np.eye(3), atol=1e-12)

    def test_recovers_tilt(self):
        for tilt in (0.0, 15.0, -20.0):
            frames = silver_frames(session_payload(1, tilt_deg=tilt))
            result = calibrate(frames, 0, 3000)
            self.assertEqual(result["calibration_status"], "ok")
            self.assertAlmostEqual(result["camera_tilt_deg"], abs(tilt), delta=1.0)
            self.assertAlmostEqual(result["thigh_length_m"], 0.45, delta=0.01)
            self.assertGreater(result["knee_stand_ref_deg"], 170)
            upright = calibrate(apply_rotation(frames, result["rotation"]), 0, 3000)
            self.assertLess(upright["camera_tilt_deg"], 0.5)

    def test_failures_keep_identity(self):
        cases = {"tilt_too_large": dict(tilt_deg=45.0), "not_still": dict(sway=40.0)}
        for status, options in cases.items():
            result = calibrate(silver_frames(session_payload(1, **options)), 0, 3000)
            self.assertEqual(result["calibration_status"], status)
            np.testing.assert_array_equal(result["rotation"], np.eye(3))
        frames = silver_frames(session_payload(1))
        self.assertEqual(calibrate(frames)["calibration_status"], "no_calibration")
        self.assertEqual(calibrate(frames, 0, 200)["calibration_status"], "too_few_frames")
        self.assertEqual(calibrate(frames, 4000, 5000)["calibration_status"], "not_standing")  # seated hold

    def test_rejects_flipped_frames(self):
        payload = session_payload(1)
        for index in (120, 150):  # one-frame upside-down skeletons, full visibility
            for point in payload["frames"][index]["world"]:
                point[1] = -point[1]
        frames, rejected = reject_implausible(silver_frames(payload))
        self.assertEqual(rejected, 2)
        self.assertFalse(frames[120]["pose_detected"])
        self.assertIsNone(frames[150]["world_landmarks"])
        self.assertEqual(reject_implausible(silver_frames(session_payload(1, tilt_deg=25.0)))[1], 0)

    def test_out_of_frame_and_hidden_joints(self):
        payload = session_payload(1)
        for frame in payload["frames"]:
            frame["image"][27][1] = 1.2  # left ankle below the image edge
        self.assertEqual(calibrate(silver_frames(payload), 0, 3000)["calibration_status"], "out_of_frame")
        payload = session_payload(1)
        for frame in payload["frames"]:
            frame["world"][REQUIRED_JOINTS[0]][3] = 0.1
        self.assertEqual(calibrate(silver_frames(payload), 0, 3000)["calibration_status"], "joints_not_visible")


class SegmentationTests(unittest.TestCase):
    def test_counts_reps(self):
        for n_reps in (1, 3, 5):
            frames = [f for f in silver_frames(session_payload(n_reps)) if f["timestamp_ms"] >= 3000]
            segments = segment_frames(frames)
            self.assertEqual(len(segments), n_reps)
            for segment, following in zip(segments, segments[1:]):
                self.assertLessEqual(segment["end_frame"], following["start_frame"])
            for segment in segments:
                self.assertLess(segment["start_frame"], segment["end_frame"])
                self.assertLess(segment["start_ms"], segment["end_ms"])

    def test_hysteresis_ignores_blips_and_unfinished_reps(self):
        t = np.arange(0, 10, 0.05)
        knee = np.full_like(t, 95.0)
        knee[(t > 2) & (t < 4)] = 170.0  # one full stand
        knee[(t > 5) & (t < 5.1)] = 170.0  # 0.05 s spike, below the dwell time
        knee[t > 8] = 170.0  # stands up and never sits back down
        self.assertEqual(len(segment_reps(knee, t)), 1)

    def test_standing_start_counts_each_stand_up(self):
        # The app's flow: calibrate standing, then stand -> sit -> stand twice, as in a recorded session.
        t = np.arange(0, 9, 1 / 30)
        knee = np.full_like(t, 164.0)
        for sit_start, sit_end in ((1.5, 3.5), (5.5, 7.5)):
            knee[(t > sit_start) & (t < sit_end)] = 88.0
        reps = segment_reps(knee, t)
        self.assertEqual(len(reps), 2)
        # Boundaries sit at the edges of the standing holds, not inside them.
        self.assertAlmostEqual(t[reps[0][0]], 1.5, delta=0.05)
        self.assertAlmostEqual(t[reps[0][1]], 3.5 + 1 / 30, delta=0.05)
        # A final sit-down with no stand-up is not a rep.
        knee[t > 8.0] = 88.0
        self.assertEqual(len(segment_reps(knee, t)), 2)

    def test_leg_hidden_mid_session(self):
        # Turning side-on hides the far leg after calibration; reps must still be found.
        payload = session_payload(3)
        for frame in payload["frames"]:
            if frame["t_ms"] >= 3500:
                for joint in (26, 28):
                    frame["world"][joint][3] = 0.2
        frames = [f for f in silver_frames(payload) if f["timestamp_ms"] >= 3000]
        self.assertEqual(len(segment_frames(frames)), 3)

    def test_hold_time_is_excluded(self):
        t = np.arange(0, 12, 1 / 30)
        knee = 95.0 + 70.0 * np.clip(np.sin(np.pi * (t - 2) / 4), 0, None) * ((t > 2) & (t < 6))
        (start, end), = segment_reps(knee, t)
        self.assertGreater(t[start], 1.5)
        self.assertLess(t[end], 6.5)

    def test_standing_threshold_follows_calibration(self):
        self.assertEqual(standing_threshold(None), 150.0)
        self.assertEqual(standing_threshold(178.0), 150.0)
        self.assertEqual(standing_threshold(155.0), 140.0)
        self.assertEqual(standing_threshold(120.0), 130.0)

    def test_partial_attempts_are_retained_without_changing_training_segmentation(self):
        t = np.arange(0, 5, 1 / 30)
        for outer, middle in ((175., 135.), (95., 140.)):
            knee = np.full_like(t, outer)
            knee[(t > 1) & (t < 3)] = middle
            self.assertEqual(segment_reps(knee, t), [])
            self.assertEqual(len(segment_reps(knee, t, include_partial=True)), 1)

    def test_partial_detection_rejects_jitter_blips_and_missing_samples(self):
        t = np.arange(0, 5, 1 / 30)
        knee = np.full_like(t, 155.)
        knee[(t > 1) & (t < 3)] = 139.  # Not enough excursion.
        self.assertEqual(segment_reps(knee, t, include_partial=True), [])
        knee[:] = 175.
        knee[(t > 1) & (t < 1.1)] = 135.  # Too brief.
        self.assertEqual(segment_reps(knee, t, include_partial=True), [])
        knee[(t > 1) & (t < 3)] = 135.
        knee[60] = np.nan
        self.assertEqual(segment_reps(knee, t, include_partial=True), [])


def image_frames(path, *, seconds=2.0, fps=30, feet_visible=True):
    """Frames from path(progress) -> (hip_x, hip_y, torso, ankle_x[, ankle_y]) in image units.

    Ankles are a torso below the hips unless ankle_y is given.
    """
    frames = []
    for i in range(int(seconds * fps)):
        hip_x, hip_y, torso, ankle_x, *ankle_y = path(i / (seconds * fps - 1))
        foot = ankle_y[0] if ankle_y else hip_y + torso
        joints = {11: (hip_x, hip_y - torso), 12: (hip_x, hip_y - torso), 23: (hip_x, hip_y), 24: (hip_x, hip_y),
                  27: (ankle_x, foot), 28: (ankle_x, foot)}
        frames.append({"timestamp_ms": round(i * 1000 / fps), "image_landmarks": [
            {"joint_id": j, "x": x, "y": y, "visibility": 0.9 if feet_visible or j < 27 else 0.1}
            for j, (x, y) in joints.items()]})
    return frames


class RepScreenTests(unittest.TestCase):
    @staticmethod
    def dip(progress):
        return float(np.sin(np.pi * progress))

    def test_sitting_and_leaning_in_place_is_kept(self):
        # The hips drop and move back, the torso looks shorter, and a foot shifts a little.
        for back, shift in ((0.0, 0.0), (0.25, 0.0), (0.0, 0.1)):
            frames = image_frames(lambda p: (0.5 - back * self.dip(p), 0.5 + 0.15 * self.dip(p),
                                             0.3 - 0.1 * self.dip(p), 0.5 + shift * self.dip(p)))
            self.assertIs(stays_in_place(frames), True)

    @staticmethod
    def walk(distance, across=lambda p: 0.0):
        """A person seen by a laptop camera at hip height (focal length 1.2 picture heights):
        hips 0.9 m, shoulders 1.4 m, ankles 0.1 m above the floor, distance(p) metres away."""
        def path(p):
            d, x = distance(p), 0.5 + 1.2 * across(p) / distance(p)
            return x, 0.5, 1.2 * 0.5 / d, x, 0.5 + 1.2 * 0.8 / d
        return path

    def test_walking_is_not_a_rep(self):
        for path in (self.walk(lambda p: 3.5 - 1.2 * p),  # a few steps to the camera
                     self.walk(lambda p: 3 + 2 * p),  # away from it
                     self.walk(lambda p: 3.0, lambda p: -1 + 2 * p),  # across the room
                     self.walk(lambda p: 3.5 - 1.2 * self.dip(p)),  # to the camera and back
                     self.walk(lambda p: 3.0, lambda p: self.dip(p))):  # across and back
            self.assertIs(stays_in_place(image_frames(path)), False)
            # Out-of-view feet: the body's size and place still decide.
            self.assertIs(stays_in_place(image_frames(path, feet_visible=False)), False)

    def test_leaning_with_planted_feet_is_kept(self):
        # A rep that starts leaning toward the camera looks short, then "grows" as the person
        # straightens up; the feet never move (demo-compare-4, rep 4).
        for start, end in ((0.2, 0.3), (0.3, 0.2)):
            frames = image_frames(lambda p: (0.5, 0.5, start + (end - start) * p, 0.5, 0.85))
            self.assertIs(stays_in_place(frames), True)

    def test_without_feet_in_view_size_and_place_decide(self):
        approaching = lambda p: (0.5, 0.5, 0.3 + 0.25 * p, 0.5)
        self.assertIs(stays_in_place(image_frames(approaching, feet_visible=False)), False)
        sitting = lambda p: (0.5, 0.5 + 0.15 * self.dip(p), 0.3 - 0.1 * self.dip(p), 0.5)
        self.assertIs(stays_in_place(image_frames(sitting, feet_visible=False)), True)

    def test_seated_start_is_not_mistaken_for_approaching(self):
        frames = image_frames(lambda p: (0.5, 0.65 - 0.15 * self.dip(p), 0.2 + 0.1 * self.dip(p), 0.5))
        self.assertIs(stays_in_place(frames, standing_start=False), True)

    def test_unknown_without_image_landmarks(self):
        self.assertIsNone(stays_in_place([{"timestamp_ms": 0, "image_landmarks": None}]))
        hidden = image_frames(lambda p: (0.5, 0.5, 0.3, 0.5))
        for frame in hidden:
            for point in frame["image_landmarks"]:
                point["visibility"] = 0.1
        self.assertIsNone(stays_in_place(hidden))
        self.assertEqual(aspect_ratio({"video_width": 1280, "video_height": 720}), 1280 / 720)
        for client in (None, {}, {"video_width": True, "video_height": 1}, {"video_width": 0, "video_height": 0}):
            self.assertEqual(aspect_ratio(client), 1.0)


class FrontendGoldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.landing = self.root / "landing"
        for payload in (session_payload(3, tilt_deg=15.0), session_payload(
                2, session_id="sess-0002", captured_at="2026-10-24T14:00:00Z", duplicate_every=25)):
            land_payload(json.dumps(payload), self.landing)

    def read(self, paths, name):
        return pq.read_table(paths[name]).to_pylist()

    def test_end_to_end(self):
        run_dir, _ = run_silver([self.landing], self.root / "silver", now=NOW)
        paths = run_gold(run_dir, self.root / "gold", now=NOW)
        features = self.read(paths, "session_rep_features")
        self.assertEqual(len(features), 5)
        self.assertTrue(all(row["is_usable"] and row["start_posture"] == "standing" for row in features))
        self.assertEqual({row["calibration_status"] for row in features}, {"ok"})
        # Tilt correction makes trunk lean match the untilted session.
        leans = {row["recording_id"]: row["trunk_lean_max_deg"] for row in features if row["rep_index"] == 0}
        tilted, level = leans.values()
        self.assertAlmostEqual(tilted, level, delta=1.0)
        self.assertAlmostEqual(level, 30.0, delta=2.0)
        self.assertTrue(all(row["knee_rom_ratio_to_baseline"] is not None for row in features))
        self.assertEqual(self.read(paths, "rep_baselines")[0]["n_reps_used"], 3)
        self.assertEqual(len(self.read(paths, "session_calibrations")), 2)
        self.assertEqual((self.root / "gold/LATEST").read_text().strip(), Path(paths["rep_baselines"]).parent.name)

    def test_walking_is_kept_but_flagged_and_never_a_baseline(self):
        payload = session_payload(3, session_id="sess-walk", participant_id="user-2")
        for frame in payload["frames"]:  # the second rep grows in the picture, as if approaching
            grow = 1 + max(0.0, (frame["t_ms"] - 9000) / 1500)
            frame["image"] = [[0.5 + (x - 0.5) * grow, 0.45 + (y - 0.45) * grow, *rest]
                              for x, y, *rest in frame["image"]]
        land_payload(json.dumps(payload), self.root / "walk")
        run_dir, _ = run_silver([self.root / "walk"], self.root / "silver", now=NOW)
        paths = run_gold(run_dir, self.root / "gold", now=NOW)
        rows = self.read(paths, "session_rep_features")
        self.assertEqual([row["exclusion_reason"] for row in rows], [None, NOT_IN_PLACE, NOT_IN_PLACE])
        self.assertEqual([row["is_usable"] for row in rows], [True, False, False])
        self.assertEqual(self.read(paths, "rep_baselines")[0]["n_reps_used"], 1)

    def test_arm_positions_table(self):
        run_dir, _ = run_silver([self.landing], self.root / "silver", now=NOW)
        paths = run_gold(run_dir, self.root / "gold", now=NOW)
        arms = self.read(paths, "arm_positions")
        features = self.read(paths, "session_rep_features")
        self.assertEqual([(r["recording_id"], r["rep_index"]) for r in arms],
                         [(r["recording_id"], r["rep_index"]) for r in features])
        # Fixture hands hang beside the hips while seated.
        self.assertEqual({r["arm_position"] for r in arms}, {"hands_support"})
        self.assertEqual({r["arm_position_version"] for r in arms}, {"arm_position_v1"})

    def test_feature_columns_match_training_gold(self):
        training = [f for f in REP_FEATURES_SCHEMA if f.name not in LABEL_COLUMNS]
        session = {f.name: f for f in SESSION_REP_FEATURES_SCHEMA}
        for field in training:
            self.assertEqual(session[field.name], field)

    def test_baselines_carry_forward(self):
        run_dir, _ = run_silver([self.landing / "user-1/sess-0001.json"], self.root / "silver", now=NOW)
        first = run_gold(run_dir, self.root / "gold", now=NOW)
        later = self.root / "later"
        land_payload(json.dumps(session_payload(2, session_id="sess-0003")), later)
        run_dir, _ = run_silver([later], self.root / "silver", now=NOW)
        paths = run_gold(run_dir, self.root / "gold2", baselines=first["rep_baselines"], now=NOW)
        self.assertEqual(self.read(paths, "rep_baselines"), self.read(first, "rep_baselines"))

    def test_incomplete_baseline_is_rebuilt(self):
        short = self.root / "short"
        land_payload(json.dumps(session_payload(1, session_id="sess-0009")), short)
        run_dir, _ = run_silver([short], self.root / "silver", now=NOW)
        first = run_gold(run_dir, self.root / "gold", now=NOW)
        self.assertEqual(self.read(first, "rep_baselines")[0]["n_reps_used"], 1)
        run_dir, _ = run_silver([self.landing / "user-1/sess-0001.json"], self.root / "silver2", now=NOW)
        paths = run_gold(run_dir, self.root / "gold2", baselines=first["rep_baselines"], now=NOW)
        self.assertEqual(self.read(paths, "rep_baselines")[0]["n_reps_used"], 3)

    def test_training_gold_skips_frontend_silver(self):
        silver = self.root / "silver"
        mapper = FrontendSessionMapper([session_payload(1)])
        mapper.write_parquet(config=PipelineConfig(input_uri=str(self.landing), output_uri=str(silver)))
        write_silver(silver, "clinic", n_participants=3)
        paths = run_training_gold(GoldConfig(str(silver), str(self.root / "gold"), 490, 1), now=NOW)
        metadata = pq.read_schema(paths["rep_features"]).metadata
        # By name, not only because they're unlabeled: nothing here can check patients.training_consent.
        self.assertEqual(json.loads(metadata[b"skipped_datasets"])["frontend"], "app recordings")

    def test_refuses_overwrite(self):
        with self.assertRaises(FileExistsError):
            land_payload(json.dumps(session_payload(3, tilt_deg=15.0)), self.landing)
        run_dir, _ = run_silver([self.landing], self.root / "silver", now=NOW)
        run_gold(run_dir, self.root / "gold", now=NOW)
        with self.assertRaisesRegex(FileExistsError, "Output already exists"):
            run_gold(run_dir, self.root / "gold", now=NOW)

    def test_cli(self):
        args = ["--env-only", "run", str(self.landing), "--silver-output", str(self.root / "silver"),
                "--output", str(self.root / "gold")]
        self.assertEqual(main(["--env-only", "silver"]), 1)  # no settings at all
        with patch.dict("os.environ", {"FRONTEND_LANDING_URI": str(self.landing)}):
            self.assertEqual(main(args), 0)
        self.assertEqual(len(list((self.root / "gold").glob("*/session_rep_features.parquet"))), 1)


class FrontendConfigTests(unittest.TestCase):
    def test_checked_in_local_settings(self):
        config = FrontendConfig.load(environ={})
        self.assertEqual(config.landing_uri, str(PROJECT_ROOT / "data/frontend/landing"))
        self.assertEqual(config.gold_uri, str(PROJECT_ROOT / "data/frontend/gold"))


if __name__ == "__main__":
    unittest.main()
