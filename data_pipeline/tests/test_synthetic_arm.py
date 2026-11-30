"""Synthetic arm faults: each moves its own measurement, keeps bones, and never uses references."""

import unittest

from data_pipeline.shared.arm_features import arm_measurements
from data_pipeline.synthetic_arm import FAULTS, max_stretch, perturb_arm, select_sources, synthesize
from data_pipeline.tests.test_arm_features import rep

OWN = {"too_low": ("arm_peak_elevation_deg", -1), "elbow_bent": ("arm_elbow_min_deg", -1),
       "arm_forward": ("arm_plane_deg", 1), "shrug": ("arm_shoulder_hike_norm", 1),
       "trunk_lean": ("arm_trunk_side_lean_deg", 1)}
SIZE = {"too_low": 30, "elbow_bent": 35, "arm_forward": 30, "shrug": 0.08, "trunk_lean": 10}


class SyntheticArmTests(unittest.TestCase):
    def test_each_fault_moves_its_own_measurement_on_either_arm(self):
        for side in ("right", "left"):
            frames = rep(side=side)
            before, _, _ = arm_measurements(frames)
            for fault in FAULTS:
                with self.subTest(side=side, fault=fault):
                    after, moved_side, _ = arm_measurements(perturb_arm(frames, side, fault, SIZE[fault]))
                    self.assertEqual(moved_side, side)
                    column, sign = OWN[fault]
                    change = sign * (after[column] - before[column])
                    self.assertGreater(change, 0.5 * SIZE[fault])

    def test_rigid_moves_keep_bone_lengths(self):
        frames = rep()
        for fault in FAULTS:
            moved = perturb_arm(frames, "right", fault, SIZE[fault])
            self.assertLess(max_stretch(frames, moved, "right", trunk=fault != "shrug"), 1e-6, fault)

    def test_the_arm_hanging_down_is_unchanged(self):
        frames = rep()
        moved = perturb_arm(frames, "right", "too_low", 40)
        self.assertEqual(frames[0]["world_landmarks"], moved[0]["world_landmarks"])

    def test_sources_skip_each_persons_three_reference_reps(self):
        rows = [{"participant_id": "p", "recording_id": f"r{i}", "rep_index": 0, "exercise_id": "shoulder_abduction",
                 "label_correct": i != 2, "is_usable": True} for i in range(6)]
        self.assertEqual([r["recording_id"] for r in select_sources(rows)], ["r4", "r5"])
        splits = [{"participant_id": "p", "split_role": "test"}]
        self.assertEqual(select_sources(rows, splits), [])
        # Roles are per exercise: train for leg raises doesn't make p train for shoulder abduction.
        scoped = [{"exercise_id": "shoulder_abduction", "participant_id": "p", "split_role": "test"},
                  {"exercise_id": "side_leg_raise", "participant_id": "p", "split_role": "train_pool"}]
        self.assertEqual(select_sources(rows, scoped), [])

    def test_synthetic_row_is_labelled_and_traceable(self):
        frames = rep()
        values, side, _ = arm_measurements(frames)
        row = {"recording_id": "r1", "rep_index": 0, "label_correct": True, "label_source": "dataset",
               "arm_moving_side": side, **values}
        made = synthesize(row, frames, "too_low", 30.0)
        self.assertFalse(made["label_correct"])
        self.assertEqual((made["label_source"], made["synthetic_fault"], made["source_recording_id"]),
                         ("synthetic", "too_low", "r1"))
        self.assertLess(made["arm_peak_elevation_deg"], values["arm_peak_elevation_deg"] - 20)

    def test_arm_quality_checks_do_not_require_visible_legs(self):
        frames = rep()
        for frame in frames:
            frame["world_landmarks"] = [p for p in frame["world_landmarks"] if p["joint_id"] < 25]
        values, side, _ = arm_measurements(frames)
        row = {"recording_id": "rehab24:arm", "rep_index": 0, "exercise_id": "shoulder_abduction",
               "label_correct": True, "arm_moving_side": side, **values}
        made = synthesize(row, frames, "too_low", 30.0)
        self.assertIsNotNone(made)
        self.assertTrue(made["is_usable"])
        self.assertIsNone(made["exclusion_reason"])


if __name__ == "__main__":
    unittest.main()
