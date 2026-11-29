"""KINECAL adapter: register filtering, frame parsing, timing, auto reps and features."""

from pathlib import Path
import math
import sys
import tempfile
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from data_pipeline import kinecal
from data_pipeline.adapters.kinecal import EXERCISE_MOVEMENTS, KINECALMapper, KINECT_V2_JOINTS
from data_pipeline.shared.features import compute_rep_features
from data_pipeline.shared.splits import assign_splits
from data_pipeline.shared.validation import validate_rep_annotations


CYCLE_S, FPS, CYCLES = 2.0, 30, 2
START_CLOCK_MS = 63690937586078


def knee_angle(t_s):
    """Seated (90 deg) -> standing (175 deg) -> seated, CYCLES times."""
    return 132.5 - 42.5 * math.cos(2 * math.pi * t_s / CYCLE_S)


def skeleton(knee_deg, *, not_tracked=(), inferred=()):
    """Kinect v2 camera-space joints for a side-symmetric person with the given knee angle."""
    thigh = math.radians(180.0 - knee_deg)  # thigh tilt back from vertical; shank stays vertical
    joints = {}
    for side, x in (("Left", -0.1), ("Right", 0.1)):
        knee = (x, 0.5, 2.5)
        hip = (x, 0.5 + 0.45 * math.cos(thigh), 2.5 + 0.45 * math.sin(thigh))
        joints.update({f"Knee{side}": knee, f"Ankle{side}": (x, 0.05, 2.5), f"Hip{side}": hip,
                       f"Shoulder{side}": (x, hip[1] + 0.5, hip[2] - 0.05),
                       f"Foot{side}": (x, 0.0, 2.4)})
    lines = []
    for name in KINECT_V2_JOINTS:
        x, y, z = joints.get(name, (0.0, 1.0, 2.5))
        state = "NotTracked" if name in not_tracked else "Inferred" if name in inferred else "Tracked"
        lines.append(f"{name} {state} {x} {y} {z} 1000.0 500.0")
    return "\n".join(lines) + "\n"


def write_kinecal(root, participants, *, body_prefix=None):
    """participants: {folder number: group or (group, has_sts)}; returns frames per recording."""
    rows = ["part_id,group,age,sex,height,weight,BMI,recorded_in_the_lab,clinically-at-risk,,,,"]
    n_frames = int(CYCLES * CYCLE_S * FPS) + 1
    for number, group in participants.items():
        group, has_sts = group if isinstance(group, tuple) else (group, True)
        rows.append(f"SPPB{number},{group},70,f,1.6,60,23,1,0,,,,")
        if not has_sts:
            continue
        skel = Path(root) / "kinecal" / number / f"{number}_STS-5" / "skel"
        skel.mkdir(parents=True)
        for i in range(n_frames):
            clock = START_CLOCK_MS + round(i * 1000 / FPS)
            name = f"{clock}.txt" if body_prefix is None else f"{body_prefix}_{clock}.txt"
            (skel / name).write_text(skeleton(knee_angle(i / FPS), inferred=("WristLeft",),
                                                        not_tracked=("WristRight",)))
    (Path(root) / "register.csv").write_text("\n".join(rows) + "\n")
    return n_frames


class KINECALMapperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.n_frames = write_kinecal(cls.root, {"2": "HA", "40": "NF", "41": ("NF", False), "300": "FHs"})
        cls.tables = KINECALMapper(cls.root).map()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_only_selected_groups_with_a_recording(self):
        recordings = self.tables.recordings.to_pylist()
        self.assertEqual([r["participant_id"] for r in recordings], ["kinecal:2", "kinecal:40"])
        fallers = KINECALMapper(self.root, groups=("FHs",), dataset_name="kinecal_fallers").map()
        self.assertEqual(fallers.recordings.column("participant_id").to_pylist(), ["kinecal:300"])
        self.assertEqual(set(fallers.recordings.column("source_dataset").to_pylist()), {"kinecal_fallers"})

    def test_timestamps_come_from_frame_clock(self):
        recording = self.tables.recordings.to_pylist()[0]
        frames = [f for f in self.tables.pose_frames.to_pylist() if f["recording_id"] == recording["recording_id"]]
        self.assertEqual(len(frames), self.n_frames)
        self.assertEqual(frames[0]["timestamp_ms"], 0)
        self.assertEqual(frames[1]["timestamp_ms"], 33)
        self.assertEqual(recording["duration_ms"], frames[-1]["timestamp_ms"])

    def test_landmarks_are_mapped_hip_centred_metres(self):
        world = self.tables.pose_frames.to_pylist()[0]["world_landmarks"]
        ids = {point["joint_id"] for point in world}
        # Right wrist (16) is NotTracked and omitted; the inferred left wrist (15) is kept.
        self.assertEqual(ids, {11, 12, 13, 14, 15, 23, 24, 25, 26, 27, 28})
        hips = [p for p in world if p["joint_id"] in (23, 24)]
        for axis in "xyz":
            self.assertAlmostEqual(sum(p[axis] for p in hips), 0.0, places=5)
        ankle = next(p for p in world if p["joint_id"] == 27)
        self.assertGreater(ankle["y"], 0.3)  # MediaPipe y points down: ankles are below the hips

    def test_auto_reps_are_assumed_normal(self):
        reps = self.tables.rep_annotations.to_pylist()
        self.assertEqual(len(reps), 2 * CYCLES)
        self.assertTrue(all(r["correct"] and r["label_source"] == "assumed_normal" and r["reviewed"] is None
                            for r in reps))

    def test_cohort_assumptions_cannot_claim_a_reviewed_or_incorrect_label(self):
        recordings = self.tables.recordings.to_pylist()
        for field, value in (("reviewed", True), ("correct", False)):
            with self.subTest(field=field):
                reps = deepcopy(self.tables.rep_annotations.to_pylist())
                reps[0][field] = value
                with self.assertRaisesRegex(ValueError, "assumed_normal"):
                    validate_rep_annotations(reps, recordings)

    def test_features_match_the_simulated_movement(self):
        frames = [f for f in self.tables.pose_frames.to_pylist() if f["recording_id"] == "kinecal:2:sts-5"]
        rep = self.tables.rep_annotations.to_pylist()[0]
        window = [f for f in frames if rep["start_frame"] <= f["frame_index"] < rep["end_frame"]]
        values, _ = compute_rep_features(window, rep["start_ms"], rep["end_ms"])
        self.assertTrue(values["is_usable"])
        self.assertAlmostEqual(values["knee_angle_min_deg"], 90.0, delta=2.0)
        self.assertAlmostEqual(values["knee_angle_max_deg"], 175.0, delta=2.0)
        self.assertLess(values["knee_asymmetry_max_deg"], 1.0)

    def test_metadata_names_the_label_policy(self):
        metadata = self.tables.rep_annotations.schema.metadata
        self.assertEqual(metadata[b"segmentation"], b"auto")
        self.assertIn(b"assumed_normal", metadata[b"label_policy"])


class KINECALValidationTests(unittest.TestCase):
    def test_balance_selection_retains_clocks_and_offsets_without_invented_labels(self):
        for exercise, movement in EXERCISE_MOVEMENTS.items():
            if exercise == "sit_to_stand":
                continue
            with self.subTest(exercise=exercise), tempfile.TemporaryDirectory() as tmp:
                write_kinecal(tmp, {"40": "NF"})
                skel = Path(tmp) / "kinecal/40" / f"40_{movement}" / "skel"
                skel.mkdir(parents=True)
                for offset in (0, 37, 81):
                    (skel / f"{START_CLOCK_MS + offset}.txt").write_text(skeleton(175))
                paths = kinecal.clean(tmp, Path(tmp) / "silver", exercise=exercise)
                recordings = pq.read_table(paths["recordings"]).to_pylist()
                frames = pq.read_table(paths["pose_frames"]).to_pylist()
                reps = pq.read_table(paths["rep_annotations"])
                self.assertEqual(len(recordings), 1)
                self.assertEqual(recordings[0]["exercise_id"], exercise)
                self.assertEqual(recordings[0]["recording_id"], f"kinecal:40:{movement.lower()}")
                self.assertEqual(recordings[0]["source_dataset"], f"kinecal_{exercise}")
                self.assertEqual([f["timestamp_ms"] for f in frames], [0, 37, 81])
                self.assertTrue(all(f["hip_world_offset"] is not None for f in frames))
                self.assertEqual(reps.num_rows, 0)
                self.assertEqual(reps.schema.metadata[b"segmentation"], b"none")
                self.assertIn(b"unlabelled", reps.schema.metadata[b"label_policy"])

    def test_unknown_exercise_is_refused(self):
        with self.assertRaisesRegex(ValueError, "exercise_id"):
            KINECALMapper(".", exercise_id="unknown")

    def test_bad_frame_line_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_kinecal(tmp, {"2": "HA"})
            frame = next((Path(tmp) / "kinecal/2/2_STS-5/skel").iterdir())
            frame.write_text("SpineBase Tracked 0.1 0.2\n")
            with self.assertRaisesRegex(ValueError, "expected"):
                KINECALMapper(tmp).map()

    def test_body_id_prefixed_frame_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            n_frames = write_kinecal(tmp, {"400": "NF"}, body_prefix="72057594037929096")
            tables = KINECALMapper(tmp).map()
            self.assertEqual(tables.recordings.column("frame_count").to_pylist(), [n_frames])
            self.assertEqual(tables.pose_frames.column("timestamp_ms").to_pylist()[1], 33)
            skel = Path(tmp) / "kinecal/400/400_STS-5/skel"
            (skel / f"1_{START_CLOCK_MS}.txt").write_text(skeleton(90.0))
            with self.assertRaisesRegex(ValueError, "several tracked bodies"):
                KINECALMapper(tmp).map()

    def test_unknown_group_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_kinecal(tmp, {"2": "XX"})
            with self.assertRaisesRegex(ValueError, "unknown group"):
                KINECALMapper(tmp).map()
        with self.assertRaises(ValueError):
            KINECALMapper(".", groups=("XX",))

    def test_no_recordings_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_kinecal(tmp, {"2": ("HA", False)})
            with self.assertRaisesRegex(ValueError, "No STS-5"):
                KINECALMapper(tmp).map()


class SharedSingleClassSplitTests(unittest.TestCase):
    def participants(self):
        both = {True, False}
        return {**{f"a:s{i:02d}": ("a", both) for i in range(1, 11)},
                **{f"web:v{i}": ("web", {True}) for i in range(3)},
                **{f"kinecal:{i}": ("kinecal", {True}) for i in range(20)}}

    def test_listed_single_class_dataset_is_split_by_fraction(self):
        rows = assign_splits(self.participants(), single_class_test_fraction={"kinecal": 0.5})
        roles = [row["split_role"] for row in rows if row["source_dataset"] == "kinecal"]
        self.assertEqual(roles.count("test"), 10)
        self.assertEqual(roles.count("train_pool"), 10)
        # Unlisted single-class datasets still go entirely to test.
        self.assertTrue(all(row["split_role"] == "test" for row in rows if row["source_dataset"] == "web"))

    def test_adding_a_shared_dataset_keeps_other_draws(self):
        without = {pid: v for pid, v in self.participants().items() if not pid.startswith("kinecal:")}
        before = {r["participant_id"]: r["split_role"] for r in assign_splits(without)}
        after = {r["participant_id"]: r["split_role"] for r in assign_splits(self.participants())}
        self.assertEqual(before, {pid: after[pid] for pid in before})

    def test_fraction_must_be_between_zero_and_one(self):
        with self.assertRaises(ValueError):
            assign_splits(self.participants(), single_class_test_fraction={"kinecal": 1.0})


class DownloadTests(unittest.TestCase):
    def test_balance_download_selects_only_requested_skeletons(self):
        root = "kinecal/1.0.3/kinecal/40/"
        frame = root + "40_Unilateral-Stance-Eyes-Open/skel/123.txt"
        with patch.object(kinecal, "list_keys", side_effect=[([], [root]), ([frame, frame + ".bin"], [])]) as listing:
            self.assertEqual(kinecal.skeleton_keys("single_leg_balance"),
                             ["kinecal/1.0.3/register.csv", frame])
        self.assertEqual(listing.call_args.args[0], root + "40_Unilateral-Stance-Eyes-Open/skel/")

    def test_sts_keys_keep_register_and_skeleton_frames_only(self):
        listings = {
            "kinecal/1.0.3/kinecal/": ([], ["kinecal/1.0.3/kinecal/2/", "kinecal/1.0.3/kinecal/40/"]),
            "kinecal/1.0.3/kinecal/2/2_STS-5/skel/": (["kinecal/1.0.3/kinecal/2/2_STS-5/skel/1.txt"], []),
            "kinecal/1.0.3/kinecal/40/40_STS-5/skel/": (["kinecal/1.0.3/kinecal/40/40_STS-5/skel/5.txt",
                                                         "kinecal/1.0.3/kinecal/40/40_STS-5/skel/x.bin"], []),
        }
        with patch.object(kinecal, "list_keys", side_effect=lambda prefix, **_: listings[prefix]):
            keys = kinecal.sts_keys()
        self.assertEqual(keys, ["kinecal/1.0.3/register.csv", "kinecal/1.0.3/kinecal/2/2_STS-5/skel/1.txt",
                                "kinecal/1.0.3/kinecal/40/40_STS-5/skel/5.txt"])

    def test_existing_files_are_not_fetched_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "register.csv").write_text("kept")
            with patch.object(kinecal, "urlopen") as fetch:
                self.assertFalse(kinecal._fetch("kinecal/1.0.3/register.csv", Path(tmp)))
            fetch.assert_not_called()



class FakeConnection:
    """Answers each GET with the next (status, headers) or raises the next exception."""

    def __init__(self, replies):
        self.replies = replies

    def request(self, method, path):
        if isinstance(self.replies[0], Exception):
            raise self.replies.pop(0)

    def getresponse(self):
        status, headers = self.replies.pop(0)
        return SimpleNamespace(status=status, read=lambda: b"data", getheader=headers.get)

    def close(self):
        pass


class PhysioNetGetTests(unittest.TestCase):
    def get(self, replies, **options):
        connection, waits = FakeConnection(replies), []
        with patch.object(kinecal.http.client, "HTTPSConnection", return_value=connection):
            kinecal._connections.value = None
            try:
                return kinecal._get("k", sleep=waits.append, **options), waits
            finally:
                self.waits = waits

    def test_throttling_and_network_errors_back_off_then_succeed(self):
        data, waits = self.get([(503, {"Retry-After": "7"}), ConnectionResetError(), (200, {})])
        self.assertEqual(data, b"data")
        self.assertEqual(waits[0], 7)  # Retry-After is honoured
        self.assertTrue(1 <= waits[1] <= 3)  # then exponential backoff with jitter

    def test_client_errors_fail_at_once_and_retries_are_bounded(self):
        with self.assertRaisesRegex(OSError, "HTTP 404"):
            self.get([(404, {})])
        self.assertEqual(self.waits, [])
        with self.assertRaisesRegex(OSError, "HTTP 500"):
            self.get([(500, {})] * 3, attempts=3)
        self.assertEqual(len(self.waits), 2)

if __name__ == "__main__":
    unittest.main()
