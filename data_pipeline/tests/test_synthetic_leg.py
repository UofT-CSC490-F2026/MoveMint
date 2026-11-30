"""Synthetic leg faults preserve bones, references and per-repetition windows."""
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.shared.leg_features import leg_measurements
from data_pipeline.synthetic_leg import FAULTS, load_windows, matches_fault, max_stretch, perturb_leg, select_sources, synthesize
from data_pipeline.tests.test_leg_features import rep


SIZE = {"too_low": 15., "knee_bent": 30., "leg_forward": 30., "hip_hike": .06, "trunk_lean": 10.}
OWN = {"too_low": ("leg_peak_abduction_deg", -1), "knee_bent": ("leg_knee_min_deg", -1),
       "leg_forward": ("leg_forward_deg", 1), "hip_hike": ("leg_hip_hike_norm", 1),
       "trunk_lean": ("leg_trunk_side_lean_deg", 1)}


class SyntheticLegTests(unittest.TestCase):
    def test_fault_direction_bone_lengths_and_hip_origin_on_both_legs(self):
        for side in ("left", "right"):
            frames = rep(side=side)
            before, _, _ = leg_measurements(frames)
            for fault in FAULTS:
                with self.subTest(side=side, fault=fault):
                    moved = perturb_leg(frames, side, fault, SIZE[fault])
                    values, found, _ = leg_measurements(moved)
                    column, sign = OWN[fault]
                    self.assertEqual(found, side)
                    self.assertGreater(sign * (values[column] - before[column]), SIZE[fault] * .45)
                    self.assertLess(max_stretch(frames, moved, side, trunk=fault != "hip_hike"), 1e-6)
                    hips = {p["joint_id"]: np.array([p[a] for a in "xyz"]) for p in moved[30]["world_landmarks"]}
                    np.testing.assert_allclose((hips[23] + hips[24]) / 2, 0, atol=1e-8)
                    self.assertEqual(frames[0]["world_landmarks"], moved[0]["world_landmarks"])

    def test_source_reference_exclusion_and_traceability(self):
        rows = [{"participant_id": "p", "recording_id": "r", "rep_index": i, "exercise_id": "side_leg_raise",
                 "label_correct": True, "is_usable": True} for i in range(6)]
        self.assertEqual([r["rep_index"] for r in select_sources(rows)], [3, 4, 5])
        self.assertEqual(select_sources(rows, [{"participant_id": "p", "split_role": "test"}]), [])
        frames = rep()
        values, side, _ = leg_measurements(frames)
        row = {**rows[3], "leg_moving_side": side, **values}
        result = synthesize(row, frames, "too_low", 15)
        self.assertEqual((result["label_correct"], result["label_source"], result["source_rep_index"]), (False, "synthetic", 3))
        self.assertTrue(result["is_usable"])

    def test_two_reps_of_the_same_recording_are_both_loaded(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "rehab24"
            folder.mkdir()
            pq.write_table(pa.Table.from_pylist(rep()), folder / "pose_frames.parquet")
            sources = [{"recording_id": "leg:r1", "rep_index": i, "start_frame": start, "end_frame": end}
                       for i, start, end in ((0, 0, 20), (1, 25, 60))]
            windows = load_windows(directory, sources)
            self.assertEqual(set(windows), {("leg:r1", 0), ("leg:r1", 1)})
            self.assertEqual(len(windows[("leg:r1", 0)]), 20)
            self.assertEqual(windows[("leg:r1", 1)][0]["frame_index"], 25)

    def test_fault_that_improves_source_geometry_is_rejected(self):
        source = {"leg_forward_deg": 50}
        self.assertFalse(matches_fault(source, {"leg_forward_deg": 40}, "leg_forward", 30))
        self.assertFalse(matches_fault(source, {"leg_forward_deg": 51}, "leg_forward", 30))
        self.assertTrue(matches_fault(source, {"leg_forward_deg": 75}, "leg_forward", 30))
