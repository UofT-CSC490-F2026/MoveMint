"""Synthetic reps: training-only, fold-local, real-calibration baselines, flag scoring."""

from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd
import joblib
import pyarrow as pa
import pyarrow.parquet as pq

from form_analysis.data import FEATURES, prepare_references
from form_analysis.contracts import FORM_FEATURES
from form_analysis.model import FormModel, fit_estimator
from form_analysis.synthetic import (
    flag_summary, score_flags, top_flag, training_rows, with_real_baselines,
)
from form_analysis.training import cross_validate, train
from data_pipeline.shared.movement_features import FEATURES as MOVEMENT_FEATURES, VERSION
from test_form_analysis import synthetic_rows as real_rows


def fake_synthetic(real: pd.DataFrame) -> pd.DataFrame:
    """Two leaning copies of every correct rep, marked like data_pipeline/synthetic.py output."""
    rows = real[real.label_correct].copy()
    out = []
    for copy in range(2):
        part = rows.copy()
        part["recording_id"] = f"synthetic:trunk_lean:{copy}:" + part.recording_id
        part["trunk_lean_max_deg"] = part.trunk_lean_max_deg + 40.0
        out.append(part)
    out = pd.concat(out, ignore_index=True)
    # Relative features are rebuilt by consumers; knee_peak_velocity_norm is a raw measurement.
    out[[name for name in FEATURES if name != "knee_peak_velocity_norm"]] = None
    out["label_correct"] = False
    out["label_source"] = "synthetic"
    out["synthetic_fault"] = "trunk_lean"
    out["magnitude"] = 40.0
    out["source_rep_id"] = rows.recording_id.tolist() * 2
    return out


class SyntheticTrainingTests(unittest.TestCase):
    def setUp(self):
        real = real_rows()
        self.scored, self.calibration = prepare_references(real)
        self.synthetic = with_real_baselines(fake_synthetic(real), self.calibration)

    def test_baselines_come_from_real_calibration(self):
        self.assertFalse(self.synthetic.recording_id.isin(self.calibration.recording_id).any())
        # Real reference lean is 20 degrees (correct reps), so +40 shows as a 40-degree delta.
        first = self.calibration.groupby("participant_id").trunk_lean_max_deg.median()
        for _, row in self.synthetic.iterrows():
            expected = row.trunk_lean_max_deg - first[row.participant_id]
            self.assertAlmostEqual(row.trunk_lean_delta_deg, expected)

    def test_fold_fit_uses_only_training_peoples_synthetic_reps(self):
        pool = self.scored[self.scored.split_role == "train_pool"]
        seen = []
        def inspect_fit(name, fitting, seed, **options):
            seen.append(fitting)
            return fit_estimator(name, fitting, seed, **options)
        with patch("form_analysis.training.fit_estimator", side_effect=inspect_fit):
            results, audit = cross_validate(pool, train_sources=("example",), seed=490,
                                            synthetic=self.synthetic)
        for index, fold in enumerate(audit):
            person = fold["validation_participant"]
            fitting = seen[2 * index]
            synthetic = fitting[fitting.label_source == "synthetic"]
            self.assertGreater(len(synthetic), 0)
            self.assertNotIn(person, set(synthetic.participant_id))
            self.assertNotIn("person-4", set(fitting.participant_id))
        for frame in results.values():  # never scored
            self.assertFalse(frame.recording_id.str.startswith("synthetic:").any())

    def test_training_rows_filters_people_and_sources(self):
        kept = training_rows(self.synthetic, participants=["person-0"], sources=("example",))
        self.assertEqual(set(kept.participant_id), {"person-0"})
        self.assertTrue(training_rows(self.synthetic, participants=["person-0"], sources=("other",)).empty)

    def test_expanded_training_preserves_synthetic_options_and_real_only_evaluation(self):
        real = real_rows()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gold = root / "gold"
            gold.mkdir()
            splits = real[["participant_id", "source_dataset", "split_role"]].drop_duplicates()
            splits["split_version"] = "split_v1"
            pq.write_table(pa.Table.from_pandas(real.drop(columns="split_role")), gold / "rep_features.parquet")
            pq.write_table(pa.Table.from_pandas(splits), gold / "participant_splits.parquet")
            movement = real[["recording_id", "rep_index"]].copy()
            for feature in MOVEMENT_FEATURES:
                movement[feature] = np.where(real.label_correct, 1., 4.)
            movement["movement_feature_version"] = VERSION
            movement["movement_events_json"] = "[]"
            pq.write_table(pa.Table.from_pandas(movement), gold / "movement_features.parquet")
            synthetic_path = root / "synthetic.parquet"
            pq.write_table(pa.Table.from_pandas(fake_synthetic(real)), synthetic_path)
            manifest = root / "manifest.json"
            manifest.write_text('{"sources": []}', encoding="utf-8")
            output = root / "trained"
            report = train(
                gold, output, train_sources=("example",), selection_source="example",
                manifest=manifest, synthetic_path=synthetic_path, synthetic_weight=.25, feature_set="movement",
            )
            self.assertEqual(report["model_input_version"], VERSION)
            self.assertEqual(report["features"], list(FORM_FEATURES + MOVEMENT_FEATURES))
            self.assertEqual(report["synthetic_training"]["synthetic_weight"], .25)
            self.assertGreater(report["counts"]["synthetic_fitted_reps"], 0)
            self.assertNotIn("person-4", report["final_training_participants"])
            self.assertTrue(all(fold["synthetic_training_reps"] > 0 for fold in report["fold_audit"]))
            scored = pd.read_csv(output / "test.csv")
            self.assertFalse(scored.recording_id.str.startswith("synthetic:").any())
            model = joblib.load(output / "model.joblib")
            self.assertEqual(model.tree_attribution_enabled, report["selected_model"] == "boosted_trees")
            payload = json.loads((output / "example-input.json").read_text())
            self.assertEqual(model.predict(**payload)["status"], "assessed")


class SyntheticWeightTests(unittest.TestCase):
    def fit_weights(self, rows, **options):
        with patch("form_analysis.estimators.make_estimator") as make:
            fit_estimator("logistic", rows, 490, **options)
        return make.return_value.fit.call_args.kwargs["classifier__sample_weight"]

    def setUp(self):
        real = real_rows()
        scored, calibration = prepare_references(real)
        synthetic = with_real_baselines(fake_synthetic(real), calibration)
        self.rows = pd.concat([scored, synthetic], ignore_index=True)
        self.synthetic = self.rows.label_source.eq("synthetic").to_numpy()
        self.incorrect = ~self.rows.label_correct.astype(bool).to_numpy()

    def test_share_of_incorrect_weight_is_fixed(self):
        for share in (0.2, 0.5, 0.8):
            weights = self.fit_weights(self.rows, synthetic_weight=share)
            self.assertAlmostEqual(weights[self.synthetic].sum() / weights[self.incorrect].sum(), share)
            self.assertAlmostEqual(weights[self.incorrect].sum(), weights[~self.incorrect].sum())

    def test_real_only_weighting_is_unchanged(self):
        real = self.rows[~self.synthetic]
        np.testing.assert_allclose(self.fit_weights(real), self.fit_weights(real, synthetic_weight=0.5))

    def test_invalid_share_is_refused(self):
        for share in (0, 1, -0.1, 1.5):
            with self.assertRaises(ValueError):
                fit_estimator("logistic", self.rows, 490, synthetic_weight=share)


class FlagScoringTests(unittest.TestCase):
    def test_top_flag_includes_unlocalized_duration(self):
        result = {"flagged_joint_groups": [{"group": "trunk_lean", "score": 0.8}],
                  "unlocalized_flags": [{"feature": "rep_duration_ratio_to_baseline",
                                         "incorrectness_contribution": 1.2}]}
        self.assertEqual(top_flag(result), ("rep_duration", ["rep_duration", "trunk_lean"]))
        self.assertEqual(top_flag({"flagged_joint_groups": [], "unlocalized_flags": []}), (None, []))

    def test_lean_fault_is_flagged_as_trunk_lean(self):
        real = real_rows()
        real["knee_rom_deg"] = 90.0  # real mistakes differ only by lean here
        scored, calibration = prepare_references(real)
        model = FormModel("logistic", fit_estimator("logistic", scored[scored.split_role == "train_pool"], 490))
        synthetic = with_real_baselines(fake_synthetic(real), calibration)
        held_out = synthetic[synthetic.participant_id == "person-4"]
        result = score_flags(model, held_out, calibration[calibration.participant_id == "person-4"])
        self.assertEqual(len(result), len(held_out))
        self.assertTrue(result.detected.all())
        self.assertTrue(result.top_matches.all())
        summary = flag_summary(result)
        self.assertEqual(summary.loc[0, "top_matches_if_detected"], 1.0)


if __name__ == "__main__":
    unittest.main()
