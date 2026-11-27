"""Synthetic-trained classifiers and measured checks feed the same coaching path."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from form_analysis.data import prepare_references
from form_analysis.demo_integration import DemoAnalysis
from form_analysis.findings import collect_findings
from form_analysis.feedback_validation import validate_response
from form_analysis.errors import FeedbackError
from form_analysis.llm_feedback import FeedbackConfig, generate_feedback
from form_analysis.model import FormModel, fit_estimator
from form_analysis.synthetic import flag_summary, model_input, score_flags, training_rows, with_real_baselines
from test_form_analysis import synthetic_rows
from test_synthetic import fake_synthetic


class SyntheticFeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        real = synthetic_rows()
        # Keep the knee range constant during fitting so lean is the learned
        # signal and a shallow bend independently exercises measured checks.
        real["knee_rom_deg"] = 90.
        real["knee_angle_min_deg"] = 90.
        real["knee_angle_max_deg"] = 180.
        scored, calibration = prepare_references(real)
        synthetic = with_real_baselines(fake_synthetic(real), calibration)
        fitting = scored[scored.split_role == "train_pool"]
        fitting = pd.concat([
            fitting, training_rows(synthetic, participants=fitting.participant_id, sources=("example",)),
        ])
        cls.references = calibration[calibration.participant_id == "person-4"].to_dict("records")
        cls.rep = scored[scored.participant_id == "person-4"].iloc[0].to_dict()
        cls.models = {
            name: FormModel(
                name, fit_estimator(name, fitting, 490, synthetic_weight=.3),
                tree_attribution_enabled=name == "boosted_trees",
            )
            for name in ("logistic", "boosted_trees")
        }

    def prediction(self, model, *, shallow=False, leaning=False):
        rep = dict(self.rep, trunk_lean_max_deg=80. if leaning else 20.)
        if shallow:
            rep.update(knee_rom_deg=45., knee_angle_min_deg=135.)
        return model.predict(rep, self.references)

    def test_both_learner_types_supply_model_only_checks_only_and_combined_findings(self):
        for name, model in self.models.items():
            for shallow, leaning, sources in (
                (False, True, {"model_attribution"}),
                (True, False, {"reference_relative_check"}),
                (True, True, {"model_attribution", "reference_relative_check"}),
            ):
                with self.subTest(model=name, shallow=shallow, leaning=leaning):
                    prediction = self.prediction(model, shallow=shallow, leaning=leaning)
                    self.assertTrue(prediction["needs_review"])
                    self.assertEqual({source for item in collect_findings(prediction) for source in item["sources"]}, sources)
                    self.assertEqual(prediction["predicted_correct"], not leaning)
            self.assertFalse(self.prediction(model)["needs_review"])

    def test_tree_person_reference_effects_preserve_old_artifact_behavior(self):
        enabled = self.models["boosted_trees"]
        explained = self.prediction(enabled, leaning=True)
        legacy = self.prediction(FormModel("boosted_trees", enabled.estimator), leaning=True)
        self.assertEqual(explained["probability_correct"], legacy["probability_correct"])
        self.assertEqual(legacy["joint_flagging_status"], "unsupported_model")
        self.assertEqual(explained["attribution_method"], "person_reference_replacement")
        self.assertIn("trunk_lean", [group["group"] for group in explained["flagged_joint_groups"]])

    def test_duration_coaching_addresses_pace_instead_of_inventing_support_needs(self):
        findings = [{"finding_id": "finding_1", "feature": "rep_duration_ratio_to_baseline"}]
        with self.assertRaises(FeedbackError):
            validate_response(json.dumps({
                "summary": "Hold onto something for support.", "finding_ids": ["finding_1"],
            }), findings)
        result = validate_response(json.dumps({
            "summary": "Try an unhurried, steady pace as you rise and sit.", "finding_ids": ["finding_1"],
        }), findings)
        self.assertIn("pace", result["summary"])

    def test_shared_range_finding_retains_both_sources_without_duplicate_cues(self):
        model = self.models["boosted_trees"]
        prediction = self.prediction(model, shallow=True, leaning=True)
        measured = deepcopy(prediction["movement_findings"][0])
        prediction["flagged_joint_groups"] = [{
            "joint_ids": measured["joint_ids"], "supporting_features": [measured],
        }]
        prediction["unlocalized_flags"] = []
        findings = collect_findings(prediction)
        self.assertEqual(len(findings), 1)
        self.assertEqual(set(findings[0]["sources"]), {"model_attribution", "reference_relative_check"})

    def test_synthetic_checker_preserves_endpoints_and_reports_check_only_coaching(self):
        rep = dict(self.rep, knee_rom_deg=45., knee_angle_min_deg=135., trunk_lean_max_deg=20.,
                   synthetic_fault="too_shallow", magnitude=.5)
        self.assertEqual(model_input(rep)["knee_angle_min_deg"], 135.)
        scored = score_flags(self.models["boosted_trees"], pd.DataFrame([rep]), pd.DataFrame(self.references))
        self.assertFalse(scored.iloc[0].detected)
        self.assertTrue(scored.iloc[0].needs_review)
        self.assertTrue(scored.iloc[0].movement_check_detected)
        self.assertTrue(scored.iloc[0].coaching_available)
        self.assertEqual(flag_summary(scored).iloc[0].coaching_available_rate, 1.)

    @unittest.skipUnless(importlib.util.find_spec("openai"), "Install requirements-llm.txt")
    def test_deferred_coaching_receives_both_sources_and_caches_the_generated_cue(self):
        for name, model in self.models.items():
            for shallow, leaning, basis in (
                (False, True, "thresholded_findings"),
                (True, False, "movement_checks"),
                (True, True, "combined_findings"),
            ):
                with self.subTest(model=name, basis=basis):
                    prediction = self.prediction(model, shallow=shallow, leaning=leaning)
                    before = deepcopy(prediction)
                    client = Mock()
                    requests = []

                    def completion(**options):
                        payload = json.loads(options["input"])
                        requests.append(payload)
                        chosen = []
                        sentences = []
                        if shallow:
                            chosen.append(next(item["finding_id"] for item in payload["findings"]
                                               if item["feature"] == "knee_angle_min_deg"))
                            sentences.append("Try lowering back toward the chair a little more comfortably.")
                        if leaning:
                            chosen.append(next(item["finding_id"] for item in payload["findings"]
                                               if item["feature"] == "trunk_lean_delta_deg"))
                            sentences.append("Keep your chest upright as you rise.")
                        return SimpleNamespace(
                            status="completed", model="mock-coach", usage=None,
                            output_text=json.dumps({"summary": " ".join(sentences), "finding_ids": chosen}),
                        )

                    client.responses.create.side_effect = completion
                    analysis = DemoAnalysis(
                        model=model,
                        feedback_generator=lambda result: generate_feedback(result, FeedbackConfig(), client=client),
                    )
                    summary = {"reps": [{"assessment": {**prediction, "llm_feedback": {"status": "pending"}}}]}
                    analysis.complete_feedback(summary)
                    analysis.complete_feedback(summary)
                    result = summary["reps"][0]["assessment"]["llm_feedback"]
                    self.assertEqual(result["status"], "generated")
                    self.assertEqual(result["feedback_basis"], basis)
                    self.assertEqual(len(requests), 1)
                    self.assertEqual(client.responses.create.call_count, 1)
                    serialized = json.dumps(requests)
                    self.assertNotIn("synthetic_fault", serialized)
                    self.assertNotIn("label_correct", serialized)
                    self.assertEqual(prediction, before)


if __name__ == "__main__":
    unittest.main()
