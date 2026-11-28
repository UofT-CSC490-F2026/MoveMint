"""Check leakage boundaries, calibration parity and saved-model prediction behaviour."""

import json
from pathlib import Path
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

from form_analysis.data import FEATURES, KEYS, calibrated_rep, load_gold, prepare_references
from form_analysis.model import FormModel, fit_estimator
from form_analysis.training import cross_validate, train


def synthetic_rows():
    rows = []
    for participant in range(5):
        for index in range(11):
            correct = index % 2 == 0
            row = {
                "recording_id": f"recording-{participant}", "rep_index": index,
                "participant_id": f"person-{participant}", "source_dataset": "example",
                "exercise_id": "sit_to_stand", "is_usable": True,
                "label_correct": correct, "label_source": "dataset", "label_reviewed": None,
                "feature_set_version": "fs_v1", "split_role": "test" if participant == 4 else "train_pool",
                "knee_rom_deg": 90.0 if correct else 40.0, "hip_rom_deg": 80.0,
                "rep_duration_ms": 2000, "trunk_lean_max_deg": 20.0 if correct else 60.0,
                "knee_asymmetry_max_deg": None, "knee_peak_velocity_norm": 2.0,
            }
            row.update(dict.fromkeys(FEATURES, None))
            row["knee_peak_velocity_norm"] = 2.0
            rows.append(row)
    return pd.DataFrame(rows)


class CalibrationTests(unittest.TestCase):
    def test_references_are_first_correct_reps_and_excluded(self):
        raw = synthetic_rows()
        scored, calibration = prepare_references(raw)
        self.assertTrue(calibration.label_correct.all())
        self.assertEqual(calibration.groupby("participant_id").rep_index.apply(tuple).unique().tolist(), [(0, 2, 4)])
        # Labels of non-reference reps do not change anyone's features.
        flipped = raw.copy()
        later = flipped.rep_index > 4
        flipped.loc[later, "label_correct"] = ~flipped.loc[later, "label_correct"]
        other, _ = prepare_references(flipped)
        np.testing.assert_allclose(scored[list(FEATURES)].astype(float), other[list(FEATURES)].astype(float), equal_nan=True)
        self.assertFalse(set(map(tuple, scored[KEYS].to_numpy())) & set(map(tuple, calibration[KEYS].to_numpy())))
        # Same formulas for offline training and future prediction, without labels.
        row = scored.iloc[0]
        refs = calibration[calibration.participant_id == row.participant_id].to_dict("records")
        rebuilt = calibrated_rep(row.to_dict(), refs)
        for name in FEATURES:
            if pd.notna(row[name]):
                self.assertAlmostEqual(rebuilt[name], row[name])

    def test_tops_up_people_with_fewer_than_three_correct_reps(self):
        raw = synthetic_rows()
        raw.loc[raw.rep_index.isin([2, 4, 6, 8, 10]), "label_correct"] = False
        _, calibration = prepare_references(raw)
        self.assertEqual(calibration.groupby("participant_id").rep_index.apply(tuple).unique().tolist(), [(0, 1, 2)])

    def test_rejects_reused_rep_or_other_person(self):
        raw = synthetic_rows().iloc[:4].to_dict("records")
        with self.assertRaisesRegex(ValueError, "distinct"):
            calibrated_rep(raw[0], raw[:3])
        raw[3]["participant_id"] = "other"
        with self.assertRaisesRegex(ValueError, "same participant"):
            calibrated_rep(raw[3], raw[:3])


class ModelTests(unittest.TestCase):
    def test_fold_fit_cannot_see_validation_or_test_people(self):
        scored, _ = prepare_references(synthetic_rows())
        pool = scored[scored.split_role == "train_pool"]
        fitting_calls = []
        def inspect_fit(name, fitting, seed):
            fitting_calls.append(set(fitting.participant_id))
            self.assertNotIn("person-4", set(fitting.participant_id))
            return fit_estimator(name, fitting, seed)
        with patch("form_analysis.training.fit_estimator", side_effect=inspect_fit):
            _, audit = cross_validate(pool, train_sources=("example",), seed=490)
        for index, fold in enumerate(audit):
            self.assertNotIn(fold["validation_participant"], fitting_calls[2 * index])
            self.assertNotIn(fold["validation_participant"], fitting_calls[2 * index + 1])

    def test_roundtrip_evidence_and_missing_signal(self):
        raw = synthetic_rows()
        scored, calibration = prepare_references(raw)
        estimator = fit_estimator("logistic", scored[scored.split_role == "train_pool"], 490)
        model = FormModel("logistic", estimator)
        rep = scored.iloc[-1].to_dict()
        refs = calibration[calibration.participant_id == rep["participant_id"]].to_dict("records")
        expected = model.predict(rep, refs)
        self.assertEqual(expected["corrections"], [])
        # Exact decomposition of the logistic decision, with missing features omitted in evidence.
        self.assertTrue(all(np.isfinite(item["value"]) for item in expected["evidence"]))
        explained_log_odds = sum(item["contribution_to_correct_log_odds"] for item in expected["evidence"])
        explained_log_odds += estimator.named_steps["classifier"].intercept_[0]
        self.assertAlmostEqual(1 / (1 + np.exp(-explained_log_odds)), expected["probability_correct"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.joblib"
            joblib.dump(model, path)
            self.assertEqual(joblib.load(path).predict(rep, refs), expected)
        rep["knee_peak_velocity_norm"] = None
        insufficient = model.predict(rep, refs)
        self.assertEqual(insufficient["status"], "insufficient_data")
        self.assertEqual(insufficient["flagged_joint_ids"], [])

    def test_incorrect_rep_has_tunable_joint_groups(self):
        scored, calibration = prepare_references(synthetic_rows())
        estimator = fit_estimator("logistic", scored[scored.split_role == "train_pool"], 490)
        model = FormModel("logistic", estimator)
        rep = scored.iloc[-2].to_dict()
        refs = calibration[calibration.participant_id == rep["participant_id"]].to_dict("records")
        result = model.predict(rep, refs, joint_flag_threshold=0)
        self.assertFalse(result["predicted_correct"])
        self.assertTrue(result["flagged_joint_ids"])
        self.assertTrue(result["flagged_joint_groups"])
        for group in result["flagged_joint_groups"]:
            self.assertTrue(group["descriptions"])
            for finding in group["supporting_features"]:
                self.assertIn(finding["comparison"]["direction"],
                              ("above_reference", "below_reference", "at_reference", "unavailable"))
        high = model.predict(rep, refs, joint_flag_threshold=1000)
        self.assertEqual(high["flagged_joint_ids"], [])
        self.assertEqual(high["probability_correct"], result["probability_correct"])
        # Absent asymmetry was imputed internally but must not generate flags.
        self.assertNotIn("knee_asymmetry", [group["group"] for group in result["flagged_joint_groups"]])
        tree_model = FormModel("boosted_trees", fit_estimator("boosted_trees", scored, 490))
        tree_result = tree_model.predict(rep, refs)
        self.assertEqual(tree_result["joint_flagging_status"], "unsupported_model")
        self.assertEqual(tree_result["flagged_joint_ids"], [])

    def test_missing_feature_imputation_is_fitted_on_training_only(self):
        scored, _ = prepare_references(synthetic_rows())
        fitting = scored[scored.participant_id != "person-4"]
        estimator = fit_estimator("logistic", fitting, 490)
        imputer = estimator.named_steps["impute"]
        self.assertAlmostEqual(imputer.statistics_[0], fitting[FEATURES[0]].median())
        self.assertEqual(imputer.statistics_[-1], 0.0)  # Entirely absent asymmetry, no fabricated measurement.
        self.assertEqual(len(imputer.statistics_), len(FEATURES))

    def test_invalid_labels_and_missing_features_fail_before_fitting(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            rows = synthetic_rows()
            splits = rows[["participant_id", "source_dataset", "split_role"]].drop_duplicates()
            splits["split_version"] = "split_v1"
            pq.write_table(pa.Table.from_pandas(splits), base / "participant_splits.parquet")
            rows = rows.drop(columns="split_role")
            invalid = rows.copy()
            invalid["label_correct"] = invalid.label_correct.astype(str)
            pq.write_table(pa.Table.from_pandas(invalid), base / "rep_features.parquet")
            with self.assertRaisesRegex(ValueError, "booleans"):
                load_gold(base)
            pq.write_table(pa.Table.from_pandas(rows.drop(columns=FEATURES[0])), base / "rep_features.parquet")
            with self.assertRaisesRegex(ValueError, "missing columns"):
                load_gold(base)

    def test_end_to_end_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            raw = synthetic_rows()
            splits = raw[["participant_id", "source_dataset", "split_role"]].drop_duplicates()
            splits["split_version"] = "split_v1"
            pq.write_table(pa.Table.from_pandas(raw.drop(columns="split_role")), base / "rep_features.parquet")
            pq.write_table(pa.Table.from_pandas(splits), base / "participant_splits.parquet")
            manifest = base / "manifest.json"
            manifest.write_text('{"sources": []}', encoding="utf-8")
            report = train(base, base / "run", train_sources=("example",), selection_source="example", manifest=manifest)
            self.assertTrue((base / "run/model.joblib").exists())
            self.assertFalse(set(report["final_training_participants"]) & set(report["test_participants"]))
            example = json.loads((base / "run/example-input.json").read_text())
            model = joblib.load(base / "run/model.joblib")
            self.assertEqual(model.predict(**example)["status"], "assessed")
            with self.assertRaisesRegex(ValueError, "overwrite"):
                train(base, base / "run", manifest=manifest)
            # Ambiguous assignments fail instead of silently merging across splits.
            pq.write_table(pa.Table.from_pandas(pd.concat([splits, splits.iloc[:1]])), base / "participant_splits.parquet")
            with self.assertRaisesRegex(ValueError, "multiple split"):
                load_gold(base)


if __name__ == "__main__":
    unittest.main()
