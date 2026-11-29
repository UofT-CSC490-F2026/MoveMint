"""Novelty vetoes, participant separation, missing evidence and artifact parity."""

from pathlib import Path
from dataclasses import replace
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from form_analysis.acceptance_gate import AcceptanceGate, GateConfig
from form_analysis.contracts import FORM_FEATURES
from form_analysis.data import prepare_references
from form_analysis.evaluation import metrics
from form_analysis.model import FormModel, fit_estimator
from form_analysis.training import cross_validate
from form_analysis.training import train
from form_analysis.gate_calibration import calibrate_model
from a2.pipelines.shared.movement_features import FEATURES as MOVEMENT_FEATURES, VERSION
from test_form_analysis import synthetic_rows


def fit_gate(rows, features, config=GateConfig()):
    # Generic test coordinates explicitly opt in with a known noise allowance.
    floors = dict(config.noise_floors)
    floors.update({f: .05 for f in features if f.startswith("feature_")})
    return AcceptanceGate.fit(rows, features, replace(config, features=tuple(features), noise_floors=tuple(floors.items())))


def good_rows(dimensions=2):
    # Two separated clusters on a diagonal: the center of the box is unsupported.
    features = tuple(f"feature_{i}" for i in range(dimensions))
    rows = []
    for person in range(5):
        for center in (-1., 1.):
            for offset in (-.02, 0., .02):
                rows.append({**dict.fromkeys(features, center + offset),
                             "participant_id": str(person), "label_correct": True,
                             "label_source": "dataset"})
    return pd.DataFrame(rows), features


class GateTests(unittest.TestCase):
    def test_ranges_and_combination_distance_cover_all_32_inputs(self):
        rows, features = good_rows(32)
        gate = fit_gate(rows, features)
        self.assertTrue(gate.assess(np.ones(32))["passed"])
        extreme = np.ones(32)
        extreme[-1] = 1e4
        result = gate.assess(extreme)
        self.assertFalse(result["passed"])
        self.assertEqual(result["out_of_range_features"], [features[-1]])
        # Each coordinate is normal; only the combination is unfamiliar.
        mixed = np.ones(32)
        mixed[::2] = -1
        result = gate.assess(mixed)
        self.assertFalse(result["passed"])
        self.assertEqual(result["out_of_range_features"], [])
        self.assertIn("outside_known_good_region", result["reasons"])
        extreme[-1] = np.inf
        self.assertIn("nonfinite_feature_value", gate.assess(extreme)["reasons"])

    def test_missing_values_do_not_become_imputed_support(self):
        rows, features = good_rows(5)
        gate = fit_gate(rows, features)
        self.assertTrue(gate.assess([1, 1, 1, 1, np.nan])["passed"])
        result = gate.assess([1, 1, 1, np.nan, np.nan])
        self.assertFalse(result["passed"])
        self.assertIn("insufficient_feature_coverage", result["reasons"])
        rows[features[-1]] = np.nan
        gate = fit_gate(rows, features)
        self.assertTrue(gate.assess([1, 1, 1, 1, np.nan])["passed"])
        self.assertTrue(gate.assess([1] * 5)["passed"])
        self.assertEqual(gate.assess([1] * 5)["unsupported_features"], [features[-1]])

    def test_bad_labels_cannot_expand_acceptance_region(self):
        rows, features = good_rows()
        extra = rows.copy()
        extra[list(features)] = 1e6
        for source, label in (("synthetic", True), ("dataset", False), ("assumed_normal", True)):
            extra["label_source"], extra["label_correct"] = source, label
            gate = fit_gate(pd.concat([rows, extra]), features)
            self.assertEqual(len(gate.references), len(rows))
            self.assertFalse(gate.assess([1e6, 1e6])["passed"])

    def test_one_person_or_no_good_data_fails_closed(self):
        rows, features = good_rows()
        for fitting in (rows[rows.participant_id == "0"], rows.iloc[:0]):
            gate = fit_gate(fitting, features)
            self.assertFalse(gate.assess([1, 1])["passed"])
            self.assertIsNone(gate.distance_threshold)

    def test_repeated_person_cannot_supply_all_neighbours(self):
        rows, features = good_rows()
        rows.loc[rows.participant_id != "0", list(features)] += 100
        gate = fit_gate(rows, features)
        score = gate._distance((np.ones(2) - gate.center) / gate.scale)
        self.assertGreater(score, .5)

    def test_constant_features_and_nonfinite_values(self):
        rows, features = good_rows()
        rows[list(features)] = 0.
        gate = fit_gate(rows, features)
        self.assertTrue(gate.assess([0, 0])["passed"])
        self.assertFalse(gate.assess([0, .1])["passed"])
        self.assertFalse(gate.assess([np.inf, 0])["passed"])

    def test_gate_vetoes_confident_prediction_in_both_paths_and_roundtrips(self):
        scored, calibration = prepare_references(synthetic_rows())
        fitting = scored[scored.split_role == "train_pool"]
        estimator = fit_estimator("logistic", fitting, 490, features=FORM_FEATURES)
        gate = fit_gate(fitting, FORM_FEATURES)
        model = FormModel("logistic", estimator, input_features=FORM_FEATURES, acceptance_gate=gate)
        rep = scored.iloc[-1].to_dict()
        rep["knee_peak_velocity_norm"] = 1e5
        rep["trunk_lean_max_deg"] = 1e5
        refs = calibration[calibration.participant_id == rep["participant_id"]].to_dict("records")
        with patch.object(estimator, "predict_proba", return_value=np.array([[.001, .999]])):
            full = model.predict(rep, refs)
            short = model.predict_correctness(rep, refs)
        for result in (full, short):
            self.assertTrue(result["classifier_predicted_correct"])
            self.assertFalse(result["predicted_correct"])
            self.assertTrue(result["needs_review"])
            self.assertEqual(result["probability_correct"], .999)
            self.assertEqual(result["flagged_joint_ids"], [])
        expected = model.predict_correctness(rep, refs)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.joblib"
            joblib.dump(model, path)
            self.assertEqual(joblib.load(path).predict_correctness(rep, refs), expected)
        # Old pickle instances fall back to the dataclass's disabled default.
        del model.acceptance_gate
        self.assertFalse(model.predict_correctness(rep, refs)["acceptance_gate"]["enabled"])

    def test_evaluation_counts_gate_veto_even_with_high_probability(self):
        rows = pd.DataFrame({"label_correct": [False, True], "participant_id": ["p", "p"],
                             "probability_correct": [.999, .999], "predicted_correct": [False, True],
                             "gate_passed": [False, True]})
        result = metrics(rows)
        self.assertEqual(result["incorrect_acceptance_rate"], 0.)
        self.assertEqual(result["false_alarm_rate"], 0.)

    def test_fold_gate_never_sees_validation_or_test_participants(self):
        scored, _ = prepare_references(synthetic_rows())
        pool = scored[scored.split_role == "train_pool"]
        _, audit = cross_validate(pool, train_sources=("example",), seed=490, model_names=("logistic",), gate_config=GateConfig())
        for fold in audit:
            self.assertNotIn(fold["validation_participant"], fold["training_participants"])
            self.assertNotIn("person-4", fold["training_participants"])
            self.assertEqual(fold["acceptance_gate"]["reference_participants"], 3)

    def test_full_movement_training_artifact_matches_offline_decisions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = synthetic_rows()
            splits = rows[["participant_id", "source_dataset", "split_role"]].drop_duplicates()
            splits["split_version"] = "split_v1"
            pq.write_table(pa.Table.from_pandas(rows.drop(columns="split_role")), root / "rep_features.parquet")
            pq.write_table(pa.Table.from_pandas(splits), root / "participant_splits.parquet")
            sidecar = rows[["recording_id", "rep_index"]].copy()
            sidecar[list(MOVEMENT_FEATURES)] = 1.
            sidecar["movement_feature_version"] = VERSION
            sidecar["movement_events_json"] = "[]"
            pq.write_table(pa.Table.from_pandas(sidecar), root / "movement_features.parquet")
            manifest = root / "manifest.json"
            manifest.write_text('{"sources": []}', encoding="utf-8")
            report = train(root, root / "run", train_sources=("example",), selection_source="example",
                           manifest=manifest, feature_set="movement", model_name="logistic", gate_config=GateConfig())
            self.assertEqual(report["acceptance_gate"]["features"], ["knee_rom_ratio_to_baseline", "trunk_lean_delta_deg", "knee_asymmetry_delta_deg", "standing_knee_deg"])
            self.assertIn("classifier_only_test", report)
            model = joblib.load(root / "run/model.joblib")
            import json
            example = json.loads((root / "run/example-input.json").read_text())
            online = model.predict_correctness(**example)
            tested = pd.read_csv(root / "run/test.csv")
            offline = tested[tested.rep_index == example["rep"]["rep_index"]].iloc[0]
            self.assertEqual(online["predicted_correct"], bool(offline.predicted_correct))
            self.assertEqual(online["acceptance_gate"]["passed"], bool(offline.gate_passed))

    def test_veto_reaches_existing_heuristic(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "form-analysis-heuristic"))
        from form_heuristics import FeedbackEngine
        engine = FeedbackEngine(choose=lambda choices: choices[0])
        payload = {"exercise_id": "sit_to_stand", "participant_id": "p", "session_id": "s"}
        rep = {"rep_index": 0, "start_ms": 0, "end_ms": 1000,
               "assessment": {"status": "assessed", "predicted_correct": False,
                              "classifier_predicted_correct": True,
                              "acceptance_gate": {"passed": False}}}
        with patch.object(engine, "measure_rep", return_value={"depth": .8}):
            result = engine.evaluate(payload, rep)
        self.assertEqual(result["reason"], "selected")
        self.assertEqual(result["selected"], "depth")

    def test_config_validation_and_assumed_normal_opt_in(self):
        for options in ({"neighbours": 0}, {"range_margin": -1}, {"distance_margin": np.inf},
                        {"minimum_coverage": 0}, {"distance_quantile": 2}):
            with self.subTest(options), self.assertRaises(ValueError):
                GateConfig(**options)
        rows, features = good_rows()
        rows["label_source"] = "assumed_normal"
        self.assertIsNone(fit_gate(rows, features).distance_threshold)
        gate = fit_gate(rows, features, GateConfig(include_assumed_normal=True))
        self.assertTrue(gate.assess([1, 1])["passed"])

    def test_noise_floor_prevents_constant_angle_rejecting_normal_webcam_jitter(self):
        rows, _ = good_rows()
        rows["trunk_lean_delta_deg"] = 0.
        gate = AcceptanceGate.fit(rows, ("trunk_lean_delta_deg",))
        self.assertTrue(gate.assess([2.])["passed"])
        self.assertFalse(gate.assess([30.])["passed"])
        self.assertEqual(gate.summary()["distance_features"], [])

    def test_default_gate_is_a_subset_and_ignores_unselected_measurements(self):
        rows, _ = good_rows()
        for f in FORM_FEATURES:
            rows[f] = rows.feature_0
        gate = AcceptanceGate.fit(rows, FORM_FEATURES)
        self.assertNotIn("knee_peak_velocity_norm", gate.features)
        self.assertEqual(len(gate.features), 3)

    def test_budget_calibration_uses_separate_normal_people_and_preserves_extreme_rejection(self):
        rows, features = good_rows()
        gate = fit_gate(rows, features)
        calibration = rows.iloc[:10].copy()
        calibration["participant_id"] = "webcam-calibration"
        calibration[list(features)] += .9
        self.assertTrue(any(not gate.assess(v)["passed"] for v in calibration[list(features)].to_numpy()))
        result = gate.calibrate_budget(calibration, referral_budget=.1)
        self.assertLessEqual(result["observed_referral_rate"], .1)
        self.assertFalse(gate.assess([100., 100.])["passed"])
        with self.assertRaisesRegex(ValueError, "separate"):
            gate.calibrate_budget(rows)
        calibration["label_source"] = "assumed_normal"
        with self.assertRaisesRegex(ValueError, "reviewed"):
            gate.calibrate_budget(calibration)

    def test_gate_referral_is_resolved_by_heuristic_before_counting(self):
        from form_analysis.session_analysis import SessionAnalysis
        from form_analysis.feedback_runtime import FeedbackRuntime
        from unittest.mock import Mock
        runtime = FeedbackRuntime()
        try:
            with patch("form_analysis.session_analysis.feedback_settings", return_value={}):
                analysis = SessionAnalysis(model=Mock(), feedback_mode="heuristic", feedback_runtime=runtime)
            for selected, scores, expected in ((None, {"depth": .1}, True), ("depth", {"depth": .8}, False),
                                                (None, {}, None)):
                rep = {"assessment": {"status": "assessed", "predicted_correct": False, "needs_review": True,
                                      "classifier_predicted_correct": True, "heuristic_review_required": True,
                                      "heuristic_review_status": "pending", "acceptance_gate": {"passed": False}}}
                analysis.heuristics = Mock()
                analysis.heuristics.evaluate.return_value = {"scores": scores, "selected": selected}
                analysis.attach_heuristic_feedback({"reps": [rep]}, {})
                self.assertIs(rep["assessment"]["predicted_correct"], expected)
                self.assertEqual(rep["assessment"]["heuristic_review_status"], "complete" if scores else "unavailable")
                self.assertFalse(rep["assessment"]["acceptance_gate"]["passed"])
                if scores:
                    analysis.attach_heuristic_feedback({"reps": [rep]}, {})
                    self.assertIs(rep["assessment"]["predicted_correct"], expected)
                    self.assertEqual(analysis.heuristics.evaluate.call_count, 1)
        finally:
            runtime.close()

    def test_frozen_model_calibration_does_not_change_classifier(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = synthetic_rows()
            scored, _ = prepare_references(raw)
            fitting = scored[scored.split_role == "train_pool"]
            base = FormModel("logistic", fit_estimator("logistic", fitting, 490, features=FORM_FEATURES), input_features=FORM_FEATURES)
            original_coefficients = base.estimator.named_steps["classifier"].coef_.copy()
            joblib.dump(base, root / "base.joblib")
            splits = raw[["participant_id", "source_dataset", "split_role"]].drop_duplicates()
            splits["split_version"] = "split_v1"
            pq.write_table(pa.Table.from_pandas(raw.drop(columns="split_role")), root / "rep_features.parquet")
            pq.write_table(pa.Table.from_pandas(splits), root / "participant_splits.parquet")
            manifest = root / "manifest.json"
            manifest.write_text('{"sources": []}', encoding="utf-8")
            with patch("form_analysis.gate_calibration.AcceptanceGate.fit", wraps=AcceptanceGate.fit) as gate_fit:
                result = calibrate_model(root / "base.joblib", root, root / "candidate",
                                         calibration_participants=["person-3"], manifest=manifest)
            fitting_people = set(gate_fit.call_args.args[0].participant_id)
            self.assertFalse({"person-3", "person-4"} & fitting_people)
            self.assertFalse(result["classifier_refitted"])
            candidate = joblib.load(root / "candidate/model.joblib")
            np.testing.assert_array_equal(candidate.estimator.named_steps["classifier"].coef_, original_coefficients)
            np.testing.assert_array_equal(candidate.estimator.predict_proba(scored[list(FORM_FEATURES)]),
                                          base.estimator.predict_proba(scored[list(FORM_FEATURES)]))
            self.assertIsNone(joblib.load(root / "base.joblib").acceptance_gate)


if __name__ == "__main__":
    unittest.main()
