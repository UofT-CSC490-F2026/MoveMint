"""Leakage and output checks for the sit-to-stand training protocol."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from a2.models import train
from a2.models.experiment import Experiment
from a2.models.one_class import PersonDistanceModel
from a2.models.rules import RulesModel, learn_threshold
from a2.pipelines.gold import run_gold
from a2.pipelines.shared.config import GoldConfig
from a2.pipelines.tests.gold_fixtures import write_silver


class TrainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        write_silver(root / "silver", "clinic", n_participants=6, reps=6)
        write_silver(root / "silver", "web", n_participants=2, reps=2, single_class=True)
        paths = run_gold(GoldConfig(str(root / "silver"), str(root / "gold"), 490, 2),
                         now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        cls.data = train.load_gold(Path(paths["rep_features"]).parent)
        cls.test_ids = set(cls.data.loc[cls.data["split_role"] == "test", "participant_id"])
        cls.pool_ids = set(cls.data.loc[cls.data["split_role"] == "train_pool", "participant_id"])
        cls.calls = []

        def recording_fit(name, frame, columns, rule_features, seed, weights=None):
            model = train.fit_model(name, frame, columns, rule_features, seed, weights=weights)
            cls.calls.append((name, frozenset(frame["participant_id"]), frame, model, weights))
            return model

        cls.experiment = Experiment(train_datasets=None)
        cls.rows, cls.report = train.run_training(cls.data, experiment=cls.experiment, timestamp="20260101T000000Z",
                                                  fit=recording_fit)
        cls.calibrated_rows, cls.calibrated = train.run_training(cls.data, experiment=cls.experiment,
                                                                 timestamp="20260101T000000Z",
                                                                 target_false_alarm=0.1)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_test_participants_never_fitted(self):
        self.assertEqual(len(self.test_ids), 4)  # 2 clinic + 2 single-class web
        for _, participants, _, _, _ in self.calls:
            self.assertFalse(participants & self.test_ids)

    def test_cv_folds_are_disjoint(self):
        cv = [row for row in self.rows if row["eval_role"] == "cv_validation"]
        for row in cv:
            fold_calls = [c for c in self.calls if row["participant_id"] not in c[1]]
            self.assertTrue(fold_calls)
        for name in train.MODEL_NAMES:
            sizes = sorted(len(p) for n, p, _, _, _ in self.calls if n == name)
            n_sets = sum(1 for n, _ in train.model_combos() if n == name)
            # each fold leaves out exactly one participant; the final refit uses all of them
            self.assertEqual(sizes, [len(self.pool_ids) - 1] * (n_sets * len(self.pool_ids))
                             + [len(self.pool_ids)] * n_sets)
        held = {}
        for row in cv:
            held.setdefault((row["run_id"], row["cv_fold"]), set()).add(row["participant_id"])
        self.assertTrue(all(len(ids) == 1 for ids in held.values()))

    def test_rules_learned_without_validation_fold(self):
        for name, participants, frame, model, weights in self.calls:
            if name != "rules_v1" or len(participants) == len(self.pool_ids):
                continue
            refit = RulesModel(model.estimator.features).fit(frame, frame["y"].to_numpy(), sample_weight=weights)
            self.assertEqual(refit.rules, model.estimator.rules)
            self.assertEqual(len(self.pool_ids - participants), 1)

    def test_learn_threshold(self):
        rule = learn_threshold(np.array([1.0, 2.0, 3.0, 10.0, 11.0, np.nan]), np.array([0, 0, 0, 1, 1, 1]))
        self.assertEqual((rule["threshold"], rule["direction"]), (6.5, "ge"))
        self.assertEqual(rule["train_balanced_accuracy"], 1.0)

    def test_outputs_written(self):
        with tempfile.TemporaryDirectory() as out:
            paths = train.write_outputs(self.rows, self.report, Path(out) / "predictions", Path(out) / "reports")
            table = pq.read_table(paths["predictions"])
            self.assertEqual(table.num_rows, len(self.rows))
            n_combos = len(train.model_combos())
            self.assertEqual(len(set(table.column("run_id").to_pylist())), n_combos)
            report = json.loads(paths["report_json"].read_text())
            self.assertEqual(len(report["combos"]), n_combos)
            self.assertIn("false_alarm_check", report["combos"][0]["test"]["web"])
            self.assertIn("unknown", report["combos"][0]["test"]["web"]["by_camera_view"])
            self.assertIn("## Test results by camera view", paths["report_md"].read_text())
            self.assertIn("## Caveats", paths["report_md"].read_text())
            with self.assertRaises(FileExistsError):
                train.write_outputs(self.rows, self.report, Path(out) / "predictions", Path(out) / "reports")

    def test_calibrate_threshold(self):
        proba = np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0])
        self.assertEqual(train.calibrate_threshold(proba, 0.1), 0.2)  # flags 1 of 10
        self.assertEqual(train.calibrate_threshold(proba, 0.0), 0.1)  # flags none
        self.assertEqual(train.calibrate_threshold([], 0.1), 0.5)

    def test_calibrated_thresholds_ignore_test_and_held_out_reps(self):
        cv = [row for row in self.calibrated_rows if row["eval_role"] == "cv_validation"]
        y = dict(zip(zip(self.data["recording_id"], self.data["rep_index"]), self.data["y"]))
        for combo in self.calibrated["combos"]:
            if combo["model_name"] not in train.CALIBRATED_MODELS:
                self.assertIsNone(combo["threshold_calibration"])
                continue
            mine = [row for row in cv if row["run_id"] == combo["run_id"]]
            for fold, threshold in combo["threshold_calibration"]["cv_thresholds"].items():
                others = [row["predicted_proba_correct"] for row in mine
                          if row["cv_fold"] != int(fold) and y[(row["recording_id"], row["rep_index"])] == 1]
                self.assertAlmostEqual(threshold, train.calibrate_threshold(others, 0.1), places=6)
            every = [row["predicted_proba_correct"] for row in mine if y[(row["recording_id"], row["rep_index"])] == 1]
            self.assertAlmostEqual(combo["threshold"], train.calibrate_threshold(every, 0.1), places=6)
            self.assertTrue(all(row["threshold"] == np.float32(combo["threshold"])
                                for row in self.calibrated_rows
                                if row["run_id"] == combo["run_id"] and row["eval_role"] == "test"))

    def test_person_distance_reads_only_correct_reps(self):
        for name, participants, frame, model, _ in self.calls:
            if name != "person_distance":
                continue
            incorrect = frame[frame["y"] == 0].copy()
            for feature in model.estimator.features:
                incorrect[feature] = incorrect[feature] * 100 + 1000  # incorrect reps must not move the fit
            shifted = PersonDistanceModel(model.estimator.features).fit(
                pd.concat([frame[frame["y"] == 1], incorrect]), np.r_[np.ones((frame["y"] == 1).sum()), np.zeros(len(incorrect))])
            self.assertEqual(shifted.center, model.estimator.center)
            self.assertAlmostEqual(shifted.distance_limit, model.estimator.distance_limit)


if __name__ == "__main__":
    unittest.main()
