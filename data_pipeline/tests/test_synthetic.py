"""Synthetic faults: signal-level perturbations, source selection and gold-shaped output."""

from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
import unittest.mock

import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from data_pipeline import synthetic as augment
from data_pipeline.gold import run_gold
from data_pipeline.shared.config import GoldConfig
from data_pipeline.shared.features import compute_rep_features, features_from_signals, rep_signals
from data_pipeline.tests.gold_fixtures import pose, write_silver


def frames(n=45, depth=90.0, lean=20.0):
    return [{"recording_id": "r", "frame_index": i, "timestamp_ms": i * 33, "pose_detected": True,
             "world_landmarks": pose(depth * np.sin(np.pi * i / (n - 1)), lean * np.sin(np.pi * i / (n - 1)))}
            for i in range(n)]


class FeaturesFromSignalsTests(unittest.TestCase):
    def test_matches_compute_rep_features(self):
        window = frames()
        values, _ = compute_rep_features(window, 0, 44 * 33)
        signals, _, leg = rep_signals(window)
        self.assertEqual(leg, values["signal_leg"])
        for name, value in features_from_signals(signals, 44 * 33).items():
            if value is None:
                self.assertIsNone(values[name], name)
            else:
                self.assertAlmostEqual(values[name], value, places=12, msg=name)


class PerturbationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signals = rep_signals(frames())[0]
        cls.duration = 44 * 33
        cls.base = features_from_signals(cls.signals, cls.duration)

    def measure(self, fault, magnitude):
        changed, scale = augment.perturb_signals(self.signals, fault, magnitude)
        return features_from_signals(changed, int(round(self.duration * scale))), scale

    def test_input_signals_are_not_modified(self):
        before = {name: y.copy() for name, (_, y, _) in self.signals.items()}
        for fault in augment.SIGNAL_FAULTS:
            augment.perturb_signals(self.signals, fault, augment.FAULT_RANGES[fault][0])
        for name, (_, y, _) in self.signals.items():
            np.testing.assert_array_equal(before[name], y)

    def test_too_shallow_reduces_range_only(self):
        values, scale = self.measure("too_shallow", 0.6)
        self.assertEqual(scale, 1.0)
        self.assertAlmostEqual(values["knee_rom_deg"], 0.6 * self.base["knee_rom_deg"], places=6)
        self.assertLess(values["hip_rom_deg"], self.base["hip_rom_deg"])
        self.assertAlmostEqual(values["knee_angle_max_deg"], self.base["knee_angle_max_deg"], places=6)
        self.assertAlmostEqual(values["trunk_lean_max_deg"], self.base["trunk_lean_max_deg"], places=6)

    def test_too_fast_compresses_time_not_shape(self):
        values, scale = self.measure("too_fast", 0.5)
        self.assertEqual(scale, 0.5)
        self.assertAlmostEqual(values["knee_rom_deg"], self.base["knee_rom_deg"], places=6)
        self.assertAlmostEqual(values["knee_peak_velocity_dps"], 2 * self.base["knee_peak_velocity_dps"], places=6)
        # Duration-normalized speed is unchanged by design, so only the duration ratio shows it.
        self.assertAlmostEqual(values["knee_peak_velocity_norm"], self.base["knee_peak_velocity_norm"], places=6)

    def test_trunk_lean_adds_degrees_at_deepest_bend(self):
        values, _ = self.measure("trunk_lean", 20.0)
        added = values["trunk_lean_max_deg"] - self.base["trunk_lean_max_deg"]
        self.assertGreater(added, 15.0)
        self.assertLessEqual(added, 20.0 + 1e-6)
        self.assertAlmostEqual(values["knee_rom_deg"], self.base["knee_rom_deg"], places=6)

    def test_asymmetry_adds_degrees_and_needs_two_legs(self):
        values, _ = self.measure("asymmetry", 15.0)
        added = values["knee_asymmetry_max_deg"] - self.base["knee_asymmetry_max_deg"]
        self.assertGreater(added, 10.0)
        self.assertLessEqual(added, 15.0 + 1e-6)
        one_leg = {k: v for k, v in self.signals.items() if k != "asymmetry"}
        with self.assertRaises(ValueError):
            augment.perturb_signals(one_leg, "asymmetry", 15.0)

    def test_unknown_fault_is_refused(self):
        with self.assertRaises(ValueError):
            augment.perturb_signals(self.signals, "wobble", 1.0)


class LandmarkPerturbationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = frames()
        cls.signals = rep_signals(cls.frames)[0]
        cls.duration = 44 * 33
        cls.base = features_from_signals(cls.signals, cls.duration)

    def measure(self, fault, magnitude, side="left"):
        moved = augment.perturb_frames(self.frames, self.signals, fault, magnitude, side=side)
        return moved, features_from_signals(rep_signals(moved)[0], self.duration)

    @staticmethod
    def lengths(window):
        p = augment._positions(window)
        size = lambda a, b: np.linalg.norm(p[:, a] - p[:, b], axis=1)
        trunk = np.linalg.norm(p[:, [11, 12]].mean(axis=1) - p[:, [23, 24]].mean(axis=1), axis=1)
        return {"thigh": size(23, 25), "shank": size(25, 27), "trunk": trunk, "pelvis": size(23, 24),
                "upper arm": size(11, 13), "forearm": size(13, 15), "right thigh": size(24, 26)}

    def test_input_frames_are_not_modified(self):
        before = augment._positions(self.frames)
        for fault in augment.LANDMARK_FAULTS:
            side = augment.VARIANTS.get(fault, ("left",))[0]
            augment.perturb_frames(self.frames, self.signals, fault, augment.FAULT_RANGES[fault][0], side=side)
        np.testing.assert_array_equal(before, augment._positions(self.frames))

    def test_bones_keep_their_lengths(self):
        base = self.lengths(self.frames)
        for fault, magnitude, side in (("trunk_lean", 25.0, "left"), ("too_shallow", 0.6, "left"),
                                       ("asymmetry", 15.0, "left"), ("stance_wide", 0.8, "left"),
                                       ("stance_narrow", 0.5, "left"), ("arm_position", 70.0, "forward"),
                                       ("arm_position", 70.0, "outward")):
            moved, _ = self.measure(fault, magnitude, side=side)
            for bone, length in self.lengths(moved).items():
                if fault == "asymmetry" and bone in ("thigh", "right thigh"):
                    continue  # the straighter leg's thigh follows the rigid pelvis
                np.testing.assert_allclose(length, base[bone], atol=1e-9, err_msg=f"{fault} {bone}")

    def test_trunk_lean_adds_degrees_at_deepest_bend(self):
        _, values = self.measure("trunk_lean", 20.0)
        added = values["trunk_lean_max_deg"] - self.base["trunk_lean_max_deg"]
        self.assertGreater(added, 15.0)
        self.assertLessEqual(added, 20.0 + 1e-6)
        self.assertAlmostEqual(values["knee_rom_deg"], self.base["knee_rom_deg"], places=6)

    def test_too_shallow_reduces_knee_range(self):
        _, values = self.measure("too_shallow", 0.6)
        self.assertAlmostEqual(values["knee_rom_deg"], 0.6 * self.base["knee_rom_deg"], delta=1.0)
        self.assertAlmostEqual(values["knee_angle_max_deg"], self.base["knee_angle_max_deg"], delta=1.0)

    def test_asymmetry_bends_one_knee_less(self):
        for side in ("left", "right"):
            _, values = self.measure("asymmetry", 15.0, side=side)
            added = values["knee_asymmetry_max_deg"] - self.base["knee_asymmetry_max_deg"]
            self.assertGreater(added, 10.0, side)
            self.assertLess(added, 20.0, side)

    def movement(self, fault, magnitude, side="left"):
        moved, values = self.measure(fault, magnitude, side=side)
        return (augment.compute_movement_features(self.frames, 0, self.duration),
                augment.compute_movement_features(moved, 0, self.duration), values)

    def test_stance_faults_change_only_how_far_apart_the_feet_are(self):
        before, after, values = self.movement("stance_wide", 0.8)
        self.assertAlmostEqual(after["stance_width_norm"] - before["stance_width_norm"], 0.8, delta=0.05)
        self.assertAlmostEqual(values["knee_rom_deg"], self.base["knee_rom_deg"], places=4)
        self.assertAlmostEqual(values["trunk_lean_max_deg"], self.base["trunk_lean_max_deg"], places=4)
        before, after, _ = self.movement("stance_narrow", 0.5)
        expected = max(augment.MIN_STANCE_WIDTH, 0.5 * before["stance_width_norm"])
        self.assertAlmostEqual(after["stance_width_norm"], expected, delta=0.05)

    def test_feet_already_close_together_are_not_narrowed(self):
        p = augment._positions(self.frames)
        hips = p[:, [23, 24]].mean(axis=1)
        for leg in ("left", "right"):  # put both ankles under the hip midpoint
            for j in augment.LEG_POINTS[leg]:
                p[:, j, 0] = hips[:, 0]
        close = augment._with_positions(self.frames, p)
        with self.assertRaises(ValueError):
            augment.perturb_frames(close, self.signals, "stance_narrow", 0.5)
        window = (close, 0, self.duration)
        self.assertIsNone(augment.synthesize_landmarks(self.source_row(), window, "stance_narrow", 0.5, 0))

    def test_arm_fault_moves_the_wrists_and_nothing_else(self):
        for direction in ("forward", "outward"):
            before, after, values = self.movement("arm_position", 70.0, side=direction)
            moved = max(np.linalg.norm([after[f"{side}_wrist_{axis}_norm"] - before[f"{side}_wrist_{axis}_norm"]
                                        for axis in ("forward", "up", "out")]) for side in ("left", "right"))
            self.assertGreater(moved, 0.3, direction)
            self.assertAlmostEqual(after["stance_width_norm"], before["stance_width_norm"], places=6)
            self.assertAlmostEqual(values["trunk_lean_max_deg"], self.base["trunk_lean_max_deg"], places=6)
        with self.assertRaises(ValueError):
            self.measure("arm_position", 70.0, side="left")

    def test_movement_features_are_measured_from_moved_points(self):
        moved, _ = self.measure("trunk_lean", 25.0)
        before = augment.compute_movement_features(self.frames, 0, self.duration)
        after = augment.compute_movement_features(moved, 0, self.duration)
        changed = [name for name in augment.MOVEMENT_FEATURES
                   if before[name] is not None and after[name] is not None and abs(after[name] - before[name]) > 1e-6]
        self.assertTrue(changed)
        self.assertNotIn("left_knee_rom_deg", changed)  # leaning the trunk leaves the knees alone

    def test_reps_that_would_stretch_bones_are_skipped(self):
        window = (self.frames, 0, self.duration)
        self.assertIsNotNone(augment.synthesize_landmarks(self.source_row(), window, "too_shallow", 0.6, 0))
        with unittest.mock.patch.object(augment, "bone_stretch", return_value=0.2):
            self.assertIsNone(augment.synthesize_landmarks(self.source_row(), window, "too_shallow", 0.6, 0))

    @staticmethod
    def source_row():
        return {"recording_id": "r", "rep_index": 0, "rep_duration_ms": 44 * 33}

    def test_too_fast_has_no_landmark_version(self):
        with self.assertRaises(ValueError):
            augment.perturb_frames(self.frames, self.signals, "too_fast", 0.5)


class RunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        write_silver(root / "silver", "clinic", n_participants=6, reps=8)
        run_gold(GoldConfig(str(root / "silver"), str(root / "gold"), 490, 2),
                 now=datetime(2026, 11, 22, tzinfo=timezone.utc))
        base = root / "gold"
        cls.gold = base / (base / "LATEST").read_text(encoding="utf-8").strip()
        cls.silver = root / "silver"
        cls.root = root

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def generate(self, name, **kwargs):
        return augment.run(self.gold, self.silver, self.root / f"{name}.parquet", **kwargs)

    def test_sources_are_correct_non_calibration_train_pool_reps(self):
        sources, synthetic = self.generate("a")
        rows = pq.read_table(self.gold / "rep_features.parquet").to_pandas()
        splits = pq.read_table(self.gold / "participant_splits.parquet").to_pandas()
        _, calibration = augment.select_sources(rows, splits, roles=("train_pool", "test"))
        calibration_ids = set(calibration.recording_id + "#" + calibration.rep_index.astype(str))
        self.assertTrue(sources.label_correct.all())
        self.assertFalse(set(synthetic.source_rep_id) & calibration_ids)
        roles = dict(zip(splits.participant_id, splits.split_role))
        self.assertEqual({roles[p] for p in synthetic.participant_id}, {"train_pool"})

    def test_output_is_gold_shaped_and_marked(self):
        sources, synthetic = self.generate("b", per_fault=2)
        gold_columns = pq.read_schema(self.gold / "rep_features.parquet").names
        self.assertTrue(set(gold_columns) <= set(synthetic.columns))
        self.assertEqual(set(synthetic.label_source), {"synthetic"})
        self.assertFalse(synthetic.label_correct.any())
        self.assertFalse(synthetic.duplicated(augment.KEYS).any())
        self.assertTrue(synthetic[list(augment.RELATIVE_FEATURES)].isna().all().all())
        self.assertEqual(len(synthetic), len(sources) * 2 * len(augment.DEFAULT_LANDMARK_FAULTS))
        for fault, (low, high) in augment.FAULT_RANGES.items():
            magnitudes = synthetic[synthetic.synthetic_fault == fault].magnitude
            self.assertTrue(magnitudes.between(low, high).all(), fault)
        # Body-point faults are measured with all movement features too.
        self.assertEqual(set(synthetic.synthetic_version), {"synth_v3"})
        self.assertTrue(set(augment.MOVEMENT_FEATURES) <= set(synthetic.columns))
        self.assertTrue(synthetic[list(augment.MOVEMENT_FEATURES)].notna().any().any())

    def test_signal_method_keeps_all_four_faults(self):
        sources, synthetic = self.generate("s", per_fault=1, method="signals")
        self.assertEqual(set(synthetic.synthetic_version), {"synth_v1"})
        self.assertEqual(len(synthetic), len(sources) * len(augment.SIGNAL_FAULTS))
        with self.assertRaisesRegex(ValueError, "too_fast has no landmark"):
            self.generate("t", faults=("too_fast",))
        with self.assertRaisesRegex(ValueError, "signals method only supports"):
            self.generate("u", faults=("stance_wide",), method="signals")

    def test_stance_and_arm_faults_are_opt_in(self):
        sources, synthetic = self.generate("g", per_fault=2, faults=augment.STANCE_ARM_FAULTS)
        self.assertEqual(set(synthetic.synthetic_fault) - set(augment.STANCE_ARM_FAULTS), set())
        arms = synthetic[synthetic.synthetic_fault == "arm_position"]
        self.assertEqual(set(arms.synthetic_side), {"forward", "outward"})
        self.assertTrue(synthetic[synthetic.synthetic_fault == "stance_wide"].stance_width_norm.notna().all())

    def test_seed_is_reproducible(self):
        _, first = self.generate("c", seed=7)
        _, second = self.generate("d", seed=7)
        _, other = self.generate("e", seed=8)
        np.testing.assert_array_equal(first.magnitude, second.magnitude)
        self.assertFalse(np.array_equal(first.magnitude, other.magnitude))

    def test_refuses_to_overwrite(self):
        self.generate("f")
        with self.assertRaises(ValueError):
            self.generate("f")


if __name__ == "__main__":
    unittest.main()
