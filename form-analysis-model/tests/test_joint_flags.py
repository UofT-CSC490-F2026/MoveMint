"""Check threshold semantics, compound chains and nonlocalizable evidence."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.joint_flags import flag_joints


def contribution(feature, value):
    return {"feature": feature, "value": 1.0, "contribution_to_correct_log_odds": value}


class JointFlagTests(unittest.TestCase):
    def test_strict_threshold_and_contribution_direction(self):
        evidence = [contribution("trunk_lean_delta_deg", -0.5),
                    contribution("knee_rom_ratio_to_baseline", 2.0)]
        self.assertEqual(flag_joints(evidence, predicted_correct=False)["flagged_joint_ids"], [])
        result = flag_joints(evidence, predicted_correct=False, threshold=0.49)
        self.assertEqual(result["flagged_joint_ids"], [11, 12, 23, 24])
        self.assertEqual(result["flagged_joint_groups"][0]["score"], 0.5)

    def test_all_groups_returned_and_overlapping_joints_deduplicated(self):
        evidence = [contribution("knee_rom_ratio_to_baseline", -1.2),
                    contribution("knee_rom_pct_of_person_max", -0.8),
                    contribution("trunk_lean_delta_deg", -0.7),
                    contribution("knee_asymmetry_delta_deg", -0.6)]
        result = flag_joints(evidence, predicted_correct=False)
        self.assertEqual(result["flagged_joint_ids"], [11, 12, 23, 24, 25, 26, 27, 28])
        self.assertEqual(len(result["flagged_joints"]), 8)
        groups = {group["group"]: group for group in result["flagged_joint_groups"]}
        self.assertEqual(set(groups), {"knee_range", "trunk_lean", "knee_asymmetry"})
        self.assertEqual(groups["knee_range"]["score"], 1.2)
        self.assertEqual(len(groups["knee_range"]["supporting_features"]), 2)
        hip = next(joint for joint in result["flagged_joints"] if joint["joint_id"] == 23)
        self.assertEqual(hip["score"], 1.2)
        self.assertEqual(set(hip["groups"]), set(groups))

    def test_one_leg_chain_and_no_unobserved_asymmetry(self):
        evidence = [contribution("knee_rom_ratio_to_baseline", -1.0),
                    contribution("knee_asymmetry_delta_deg", -2.0)]
        for side, expected in (("left", [23, 25, 27]), ("right", [24, 26, 28])):
            result = flag_joints(evidence, predicted_correct=False, signal_leg=side)
            self.assertEqual(result["flagged_joint_ids"], expected)
            self.assertEqual(len(result["flagged_joint_groups"]), 1)

    def test_duration_cannot_identify_joints(self):
        result = flag_joints([contribution("rep_duration_ratio_to_baseline", -2)], predicted_correct=False)
        self.assertEqual(result["flagged_joint_ids"], [])
        self.assertEqual(len(result["unlocalized_flags"]), 1)

    def test_correct_prediction_and_high_threshold_have_no_flags(self):
        evidence = [contribution("knee_peak_velocity_norm", -2)]
        self.assertEqual(flag_joints(evidence, predicted_correct=True)["flagged_joint_ids"], [])
        self.assertEqual(flag_joints(evidence, predicted_correct=False, threshold=3)["flagged_joint_ids"], [])

    def test_invalid_threshold_rejected(self):
        for threshold in (-1, float("nan"), float("inf"), True):
            with self.assertRaisesRegex(ValueError, "finite nonnegative"):
                flag_joints([], predicted_correct=False, threshold=threshold)


if __name__ == "__main__":
    unittest.main()
