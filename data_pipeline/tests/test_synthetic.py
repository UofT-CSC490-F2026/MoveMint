"""Synthetic faults: signal-level perturbations, source selection and gold-shaped output."""

from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest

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
        for fault, (low, _) in augment.FAULT_RANGES.items():
            augment.perturb_signals(self.signals, fault, low)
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
        self.assertEqual(len(synthetic), len(sources) * 2 * len(augment.FAULTS))
        for fault, (low, high) in augment.FAULT_RANGES.items():
            magnitudes = synthetic[synthetic.synthetic_fault == fault].magnitude
            self.assertTrue(magnitudes.between(low, high).all(), fault)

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
