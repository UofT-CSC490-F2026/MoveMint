"""Check reference direction, physical magnitude and compound descriptions."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.comparisons import add_comparisons, describe_comparison
from form_analysis.joint_flags import flag_joints


class ComparisonTests(unittest.TestCase):
    def test_knee_range_below_reference_has_physical_and_percent_difference(self):
        result = describe_comparison("knee_rom_ratio_to_baseline", {"knee_rom_deg": 45}, {"knee_rom_ref_deg": 80})
        self.assertEqual(result["direction"], "below_reference")
        self.assertEqual(result["signed_difference"], -35)
        self.assertEqual(result["absolute_difference"], 35)
        self.assertEqual(result["percent_difference"], -43.75)
        self.assertEqual(result["unit"], "deg")
        self.assertIn("smaller", result["description"])

    def test_compound_asymmetry_above_zero_reference_uses_degrees(self):
        result = describe_comparison("knee_asymmetry_delta_deg", {"knee_asymmetry_max_deg": 12}, {"knee_asymmetry_ref_deg": 0})
        self.assertEqual(result["direction"], "above_reference")
        self.assertIsNone(result["percent_difference"])
        self.assertIn("12 deg greater", result["description"])
        self.assertIn("left and right knee angles", result["description"])

    def test_equal_missing_and_maximum_reference(self):
        equal = describe_comparison("trunk_lean_delta_deg", {"trunk_lean_max_deg": 20}, {"trunk_lean_ref_deg": 20})
        self.assertEqual(equal["direction"], "at_reference")
        missing = describe_comparison("trunk_lean_delta_deg", {"trunk_lean_max_deg": 20}, {"trunk_lean_ref_deg": None})
        self.assertEqual(missing["direction"], "unavailable")
        self.assertIsNone(missing["signed_difference"])
        maximum = describe_comparison("knee_rom_pct_of_person_max", {"knee_rom_deg": 90}, {"knee_rom_max_ref_deg": 100})
        self.assertIn("maximum", maximum["description"])
        self.assertEqual(maximum["percent_difference"], -10)

    def test_duration_and_normalized_speed_wording(self):
        duration = describe_comparison("rep_duration_ratio_to_baseline", {"rep_duration_ms": 3000}, {"rep_duration_ref_ms": 2000})
        self.assertIn("50% longer", duration["description"])
        self.assertEqual(duration["signed_difference"], 1000)
        speed = describe_comparison("knee_peak_velocity_norm", {"knee_peak_velocity_norm": 6}, {"normalized_speed_ref": 4})
        self.assertEqual(speed["unit"], "dimensionless")
        self.assertIn("Normalized", speed["description"])

    def test_enrichment_keeps_model_contribution_separate_from_direction(self):
        # The reference median and maximum differ; the evidence sign must not set direction.
        calibration = [{"participant_id": "p", "exercise_id": "sit_to_stand", "recording_id": "r",
                        "rep_index": index, "is_usable": True, "knee_rom_deg": rom,
                        "hip_rom_deg": 80, "rep_duration_ms": 2000, "trunk_lean_max_deg": 20,
                        "knee_asymmetry_max_deg": 5, "knee_peak_velocity_norm": speed}
                       for index, (rom, speed) in enumerate(((60, 2), (80, 4), (100, 6)))]
        evidence = [{"feature": feature, "value": value, "contribution_to_correct_log_odds": -2}
                    for feature, value in (("knee_rom_ratio_to_baseline", 1.125),
                                           ("knee_rom_pct_of_person_max", 90),
                                           ("rep_duration_ratio_to_baseline", 1.5),
                                           ("knee_peak_velocity_norm", 6))]
        rep = {"knee_rom_deg": 90, "rep_duration_ms": 3000, "knee_peak_velocity_norm": 6}
        enriched = add_comparisons(evidence, rep, calibration)
        self.assertEqual(enriched[0]["comparison"]["direction"], "above_reference")
        self.assertEqual(enriched[1]["comparison"]["direction"], "below_reference")
        self.assertEqual(enriched[3]["comparison"]["reference_value"], 4)
        self.assertNotIn("comparison", evidence[0])  # Input remains unchanged.
        flags = flag_joints(enriched, predicted_correct=False)
        knee = next(group for group in flags["flagged_joint_groups"] if group["group"] == "knee_range")
        self.assertEqual(len(knee["descriptions"]), 2)
        self.assertEqual(flags["unlocalized_flags"][0]["comparison"]["direction"], "above_reference")
        for item in enriched:
            self.assertNotIn("too ", item["comparison"]["description"])


if __name__ == "__main__":
    unittest.main()
