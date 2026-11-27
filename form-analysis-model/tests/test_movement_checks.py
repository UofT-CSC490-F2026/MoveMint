"""Catch measured shortfalls even when a classifier passes a rep."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.demo_integration import reference_eligible
from form_analysis.model import FormModel
from form_analysis.movement_checks import check_movement
from form_analysis.llm_feedback import collect_findings
from test_form_analysis import synthetic_rows


class MovementCheckTests(unittest.TestCase):
    def examples(self):
        refs = synthetic_rows().to_dict("records")[:3]
        for row in refs:
            row.update(knee_rom_deg=90., knee_angle_min_deg=90., knee_angle_max_deg=180.)
        rep = deepcopy(refs[0])
        rep.update(rep_index=99, signal_leg="left")
        return rep, refs

    def test_shallow_depth_and_incomplete_extension_are_distinct(self):
        rep, refs = self.examples()
        rep.update(knee_angle_min_deg=135., knee_rom_deg=45.)
        findings = check_movement(rep, refs)
        self.assertEqual([f["issue"] for f in findings], ["shallower_knee_bend"])
        self.assertEqual(findings[0]["joint_ids"], [23, 25, 27])
        self.assertEqual(findings[0]["comparison"]["signed_difference"], 45.)
        rep.update(knee_angle_min_deg=90., knee_angle_max_deg=140., knee_rom_deg=50.)
        self.assertEqual(check_movement(rep, refs)[0]["issue"], "reduced_knee_extension")

    def test_matching_small_differences_and_unavailable_endpoints(self):
        rep, refs = self.examples()
        self.assertEqual(check_movement(rep, refs), [])
        rep.update(knee_angle_min_deg=95., knee_angle_max_deg=175., knee_rom_deg=80.)
        self.assertEqual(check_movement(rep, refs), [])
        for row in [rep, *refs]:
            row.pop("knee_angle_min_deg")
            row.pop("knee_angle_max_deg")
        rep["knee_rom_deg"] = 40.
        self.assertEqual(check_movement(rep, refs)[0]["issue"], "reduced_knee_range")
        refs[0]["knee_rom_deg"] = None
        self.assertEqual(check_movement(rep, refs), [])

    def test_classifier_pass_does_not_suppress_measured_shortfall(self):
        rep, refs = self.examples()
        rep.update(knee_angle_min_deg=135., knee_rom_deg=45.)
        estimator = Mock()
        estimator.predict_proba.return_value = np.array([[.01, .99]])
        # A legacy tree exposes no attribution, demonstrating that detection
        # does not depend on adverse feature contributions or their threshold.
        result = FormModel("boosted_trees", estimator).predict(rep, refs, joint_flag_threshold=1000)
        self.assertTrue(result["predicted_correct"])
        self.assertEqual(result["probability_correct"], .99)
        self.assertTrue(result["needs_review"])
        self.assertEqual(result["flagged_joint_ids"], [])
        self.assertEqual(collect_findings(result)[0]["feature"], "knee_angle_min_deg")

    def test_shallow_attempt_cannot_supply_reference(self):
        rep, _ = self.examples()
        rep["calibration_status"] = "ok"
        self.assertTrue(reference_eligible(rep))
        rep["knee_angle_min_deg"] = 135.
        self.assertFalse(reference_eligible(rep))


if __name__ == "__main__":
    unittest.main()
