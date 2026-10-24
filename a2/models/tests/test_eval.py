"""Checks for the evaluation stage: it reproduces train.py's metrics and gates regressions."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from a2.models import eval as evaluation
from a2.models import train
from a2.models.experiment import Experiment
from a2.pipelines.gold import run_gold
from a2.pipelines.shared.config import GoldConfig
from a2.pipelines.shared.gold_schema import REP_PREDICTION_SCHEMA
from a2.pipelines.tests.gold_fixtures import write_silver


class EvalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        write_silver(root / "silver", "clinic", n_participants=6, reps=6)
        write_silver(root / "silver", "web", n_participants=2, reps=2, single_class=True)
        cls.gold_base = root / "gold"
        run_gold(GoldConfig(str(root / "silver"), str(cls.gold_base), 490, 2),
                 now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        latest = (cls.gold_base / "LATEST").read_text(encoding="utf-8").strip()
        rows, cls.report = train.run_training(train.load_gold(cls.gold_base / latest),
                                             experiment=Experiment(train_datasets=None), timestamp="20260101T000000Z")
        cls.reports_dir = root / "reports"
        paths = train.write_outputs(rows, cls.report, root / "predictions", cls.reports_dir)
        cls.predictions = paths["predictions"]
        # A worse candidate: every web (all-correct) rep flagged, so its false-alarm rate is 1.
        worse = [{**row, "run_id": row["run_id"].replace("20260101T000000Z", "20260102T000000Z")}
                 for row in rows]
        for row in worse:
            if row["participant_id"].startswith("web") and row["eval_role"] == "test":
                row.update(predicted_proba_correct=0.0, predicted_correct=False)
        cls.worse = root / "predictions" / "20260102T000000Z.parquet"
        pq.write_table(pa.Table.from_pylist(worse, schema=REP_PREDICTION_SCHEMA), cls.worse)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def evaluate(self, predictions, baseline=None):
        return evaluation.run_evaluation(predictions, baseline, self.gold_base, reports_dir=self.reports_dir,
                                         n_bootstrap=200, timestamp="20260103T000000Z")

    def test_matches_training_report(self):
        result = self.evaluate(self.predictions)
        self.assertEqual(result["candidate"]["selected_run_id"], self.report["selected"]["run_id"])
        trained = {c["run_id"]: c for c in self.report["combos"]}
        self.assertEqual(set(trained), {c["run_id"] for c in result["candidate"]["combos"]})
        for combo in result["candidate"]["combos"]:
            expected = trained[combo["run_id"]]
            for metric in evaluation.METRICS:
                self.assertEqual(combo["cv"][metric]["mean"], expected["cv"][metric]["mean"])
            self.assertEqual(combo["test"]["web"]["false_alarm_check"],
                             expected["test"]["web"]["false_alarm_check"])
            ci = combo["cv"]["balanced_accuracy"]["ci95"]
            self.assertLessEqual(ci["low"], combo["cv"]["balanced_accuracy"]["mean"])
            self.assertGreaterEqual(ci["high"], combo["cv"]["balanced_accuracy"]["mean"])

    def test_sweep_at_trained_threshold_matches_cv(self):
        combo = self.evaluate(self.predictions)["candidate"]["combos"][0]
        row = next(r for r in combo["threshold_sweep"] if r["threshold"] == combo["threshold"])
        self.assertAlmostEqual(row["cv_balanced_accuracy"], combo["cv"]["balanced_accuracy"]["mean"])

    def test_same_run_passes_gate(self):
        copy = self.worse.with_name("copy.parquet")
        copy.write_bytes(self.predictions.read_bytes())
        gate = self.evaluate(copy, self.predictions)["comparison"]["gate"]
        self.assertTrue(gate["passed"], gate["reasons"])

    def test_more_false_alarms_fail_gate(self):
        result = self.evaluate(self.worse, self.predictions)
        gate = result["comparison"]["gate"]
        self.assertFalse(gate["passed"])
        self.assertTrue(any("web false-alarm rate rose" in reason for reason in gate["reasons"]))
        self.assertEqual(len(result["comparison"]["shared_combos"]), len(train.model_combos()))

    def test_parse_run_id(self):
        self.assertEqual(evaluation.parse_run_id("rules_v1-relative_only-20261023T175540Z"),
                         ("rules_v1", "relative_only"))

    def test_outputs_written(self):
        result = self.evaluate(self.worse, self.predictions)
        with tempfile.TemporaryDirectory() as out:
            paths = evaluation.write_outputs(result, out)
            self.assertIn("comparison", json.loads(paths["json"].read_text()))
            text = paths["md"].read_text()
            self.assertIn("## Gate", text)
            self.assertIn("## Threshold sweep", text)
            with self.assertRaises(FileExistsError):
                evaluation.write_outputs(result, out)


if __name__ == "__main__":
    unittest.main()
