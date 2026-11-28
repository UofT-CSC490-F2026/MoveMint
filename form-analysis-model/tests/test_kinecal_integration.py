"""Cohort assumptions, participant separation and duration-independent form training."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from form_analysis.contracts import FORM_FEATURES, FORM_INPUT_VERSION
from form_analysis.data import load_gold, model_input, prepare_references
from form_analysis.demo_integration import DemoAnalysis
from form_analysis.evaluation import metrics
from form_analysis.findings import collect_findings
from form_analysis.llm_feedback import FeedbackConfig, generate_feedback
from form_analysis.model import FormModel, fit_estimator
from form_analysis.pace_checks import MIN_DURATION_RATIO, check_pace
from form_analysis.training import cross_validate, eligible_rows, train
from test_form_analysis import synthetic_rows
from test_synthetic import fake_synthetic


def with_cohort_rows():
    real = synthetic_rows()
    cohorts = []
    for role in ("train_pool", "test"):
        cohort = real[real.participant_id == "person-0"].iloc[:7].copy()
        cohort["participant_id"] = f"kinecal:{role}"
        cohort["recording_id"] = f"kinecal:{role}:sts-5"
        cohort["source_dataset"] = "kinecal"
        cohort["split_role"] = role
        cohort["label_source"] = "assumed_normal"
        cohort["label_correct"] = True
        cohort["knee_rom_deg"] = 90.
        cohort["trunk_lean_max_deg"] = 20.
        # Later normal reps are slower, but have the same form measurements.
        cohort.loc[cohort.rep_index >= 3, "rep_duration_ms"] = 3500
        cohorts.append(cohort)
    return pd.concat([real, *cohorts], ignore_index=True)


class KinecalTrainingTests(unittest.TestCase):
    def test_cohort_rows_are_eligible_but_never_fitted_as_form_labels(self):
        rows = with_cohort_rows()
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "manifest.json"
            manifest.write_text('{"sources": []}', encoding="utf-8")
            eligible, _ = eligible_rows(rows, manifest)
        self.assertEqual(len(eligible[eligible.label_source == "assumed_normal"]), 14)
        scored, calibration = prepare_references(eligible)
        synthetic = fake_synthetic(scored)
        fitting = []

        def inspect_fit(name, rows, seed, **options):
            fitting.append(rows)
            return fit_estimator(name, rows, seed, **options)

        pool = scored[scored.split_role == "train_pool"]
        with patch("form_analysis.training.fit_estimator", side_effect=inspect_fit):
            predictions, audit = cross_validate(
                pool, train_sources=("example", "kinecal"), seed=490,
                synthetic=synthetic, features=FORM_FEATURES,
            )
        for fold, rows in zip(audit, fitting[::2]):
            self.assertFalse(rows.label_source.eq("assumed_normal").any())
            self.assertNotIn(fold["validation_participant"], set(rows.participant_id))
            self.assertNotIn("kinecal:test", set(rows.participant_id))
        # Senior synthetic training remains an explicit research option.
        self.assertTrue(any(((rows.participant_id == "kinecal:train_pool") &
                             rows.label_source.eq("synthetic")).any() for rows in fitting))
        for frame in predictions.values():
            cohort = frame[frame.source_dataset == "kinecal"]
            self.assertEqual(len(cohort), 4)
            scores = metrics(cohort)
            self.assertEqual(scores["label_basis"], "cohort_assumption")
            self.assertIsNone(scores["balanced_accuracy"])
            self.assertIsNone(scores["incorrect_detection_rate"])

    def test_real_only_training_persists_policy_and_app_cohort_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = with_cohort_rows()
            splits = rows[["participant_id", "source_dataset", "split_role"]].drop_duplicates()
            splits["split_version"] = "split_v1"
            pq.write_table(pa.Table.from_pandas(rows.drop(columns="split_role")), root / "rep_features.parquet")
            pq.write_table(pa.Table.from_pandas(splits), root / "participant_splits.parquet")
            manifest = root / "manifest.json"
            manifest.write_text('{"sources": []}', encoding="utf-8")
            output = root / "trained"
            with self.assertRaisesRegex(ValueError, "no fitted reps from kinecal"):
                train(root, root / "unfitted", train_sources=("example", "kinecal"),
                      selection_source="example", manifest=manifest)
            report = train(root, output, train_sources=("example",),
                           selection_source="example", manifest=manifest)
            self.assertIsNone(report["synthetic_training"])
            self.assertEqual(report["counts"]["synthetic_fitted_reps"], 0)
            self.assertEqual(report["features"], list(FORM_FEATURES))
            self.assertEqual(report["model_input_version"], FORM_INPUT_VERSION)
            self.assertNotIn("kinecal:train_pool", report["final_training_participants"])
            checks = report["cohort_checks"]
            self.assertEqual({check["split_role"] for check in checks}, {"test", "train_pool"})
            self.assertTrue(all(check["n_assessed"] == 4 for check in checks))
            cohort_csv = pd.read_csv(output / "cohort-checks.csv")
            self.assertTrue((cohort_csv.rep_index >= 3).all())
            model = joblib.load(output / "model.joblib")
            self.assertTrue(model.pace_checks_enabled)
            prepared, calibration = prepare_references(rows)
            rep = prepared[prepared.participant_id == "kinecal:test"].iloc[0]
            refs = [model_input(row) for _, row in calibration[calibration.participant_id == rep.participant_id].iterrows()]
            slow = model.predict(model_input(rep), refs)
            normal = model.predict(dict(model_input(rep), rep_duration_ms=2000), refs)
            self.assertEqual(slow["probability_correct"], normal["probability_correct"])
            self.assertEqual(slow["evidence"], normal["evidence"])
            self.assertFalse(slow["pace_needs_review"])
            self.assertNotIn("rep_duration_ratio_to_baseline", [f["feature"] for f in collect_findings(slow)])
            with self.assertRaisesRegex(ValueError, "assumed_normal is evaluation-only"):
                train(root, root / "invalid", train_sources=("kinecal",), manifest=manifest)
            bad = rows.drop(columns="split_role").copy()
            bad.loc[bad.label_source.eq("assumed_normal"), "label_reviewed"] = True
            pq.write_table(pa.Table.from_pandas(bad), root / "rep_features.parquet")
            with self.assertRaisesRegex(ValueError, "assumed_normal"):
                load_gold(root)


class SeparatePaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows, calibration = prepare_references(synthetic_rows())
        cls.refs = [model_input(row) for _, row in calibration[calibration.participant_id == "person-4"].iterrows()]
        cls.rep = model_input(rows[(rows.participant_id == "person-4") & rows.label_correct].iloc[0])
        cls.model = FormModel(
            "logistic", fit_estimator("logistic", rows[rows.split_role == "train_pool"], 490, features=FORM_FEATURES),
            input_features=FORM_FEATURES, model_input_version=FORM_INPUT_VERSION, pace_checks_enabled=True,
        )

    def test_fast_pace_gets_findings_without_changing_form_probability_or_joints(self):
        normal = self.model.predict(self.rep, self.refs)
        fast = self.model.predict(dict(self.rep, rep_duration_ms=900), self.refs)
        self.assertEqual(normal["probability_correct"], fast["probability_correct"])
        self.assertTrue(fast["predicted_correct"])
        self.assertFalse(fast["form_needs_review"])
        self.assertTrue(fast["pace_needs_review"])
        self.assertTrue(fast["needs_review"])
        findings = collect_findings(fast)
        self.assertEqual([item["feature"] for item in findings], ["rep_duration_ratio_to_baseline"])
        self.assertEqual(findings[0]["joint_ids"], [])
        self.assertEqual(fast["flagged_joint_ids"], [])

    def test_rule_threshold_invalid_values_and_slower_reps(self):
        for duration in (1300, 2000, 4000, None, float("nan"), 0, -1):
            self.assertEqual(check_pace(dict(self.rep, rep_duration_ms=duration), self.refs), [])
        self.assertEqual(MIN_DURATION_RATIO, .65)
        self.assertTrue(check_pace(dict(self.rep, rep_duration_ms=1299), self.refs))
        refs = deepcopy(self.refs)
        refs[0]["rep_duration_ms"] = None
        self.assertEqual(check_pace(dict(self.rep, rep_duration_ms=900), refs), [])

    def test_old_artifact_missing_pace_field_remains_compatible(self):
        legacy = FormModel("logistic", fit_estimator("logistic", prepare_references(synthetic_rows())[0], 490))
        del legacy.pace_checks_enabled  # Simulate a joblib object saved before this field existed.
        result = legacy.predict(dict(self.rep, rep_duration_ms=900), self.refs)
        self.assertFalse(result["pace_needs_review"])

    @unittest.skipUnless(importlib.util.find_spec("openai"), "Install requirements-llm.txt")
    def test_pace_only_finding_reaches_deferred_coaching_once(self):
        prediction = self.model.predict(dict(self.rep, rep_duration_ms=900), self.refs)
        client = Mock()
        client.responses.create.return_value = SimpleNamespace(
            status="completed", model="mock-coach", usage=None,
            output_text=json.dumps({"summary": "Try an unhurried, steady pace as you rise and sit.",
                                    "finding_ids": ["finding_1"]}),
        )
        analysis = DemoAnalysis(model=self.model, feedback_generator=lambda result: generate_feedback(
            result, FeedbackConfig(), client=client,
        ))
        summary = {"reps": [{"assessment": {**prediction, "llm_feedback": {"status": "pending"}}}]}
        analysis.complete_feedback(summary)
        analysis.complete_feedback(summary)
        self.assertEqual(client.responses.create.call_count, 1)
        payload = json.loads(client.responses.create.call_args.kwargs["input"])
        self.assertTrue(payload["predicted_correct"])
        self.assertEqual(payload["feedback_basis"], "movement_checks")
        self.assertEqual(payload["findings"][0]["feature"], "rep_duration_ratio_to_baseline")
        self.assertNotIn("label_source", json.dumps(payload))
        self.assertEqual(summary["reps"][0]["assessment"]["llm_feedback"]["status"], "generated")


if __name__ == "__main__":
    unittest.main()
