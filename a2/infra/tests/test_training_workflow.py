"""Training workflow contracts on synthetic gold; all S3 interactions stay in memory."""

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import pyarrow.parquet as pq

from a2.infra.scripts import workflow
from a2.infra.tests.test_workflow import MemoryS3
from a2.infra.worker import training_worker as training, workflow_worker as worker
from a2.models import train
from a2.models.experiment import load_experiment
from a2.pipelines.gold import run_gold
from a2.pipelines.shared.config import GoldConfig
from a2.pipelines.tests.gold_fixtures import write_silver


STORAGE = SimpleNamespace(raw_bucket="raw", cleaned_bucket="cleaned")
# Small and fast: two models, the synthetic "clinic" source as the selection headline.
EXPERIMENT = {"name": "test_v1", "train_datasets": ["clinic"], "models": ["rules_v1", "logreg"],
              "source_shares": None, "selection": {"metric_source": "clinic"}}


class TrainingWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.tmp.name)
        write_silver(root / "silver", "clinic", n_participants=6, reps=6)
        write_silver(root / "silver", "web", n_participants=2, reps=2, single_class=True)
        cls.gold_base = root / "gold"
        cls.experiment = root / "experiment.json"
        cls.experiment.write_text(json.dumps(EXPERIMENT), encoding="utf-8")
        cls.manifest = root / "youtube_manifest.json"
        cls.manifest.write_text(json.dumps({"sources": []}), encoding="utf-8")
        # The frozen baseline: the same protocol on an earlier gold build of the same data.
        config = GoldConfig(str(root / "silver"), str(cls.gold_base), 490, 2)
        baseline_gold = Path(run_gold(config, now=datetime(2026, 1, 1, tzinfo=timezone.utc))["rep_features"]).parent
        rows, report = train.run_training(train.load_gold(baseline_gold), experiment=load_experiment(cls.experiment),
                                          timestamp="20260101T000000Z")
        paths = train.write_outputs(rows, report, cls.gold_base / "predictions", root / "reports")
        cls.baseline = paths["predictions"]
        cls.candidate_gold = Path(run_gold(config, now=datetime(2026, 1, 2, tzinfo=timezone.utc))["rep_features"]).parent

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.s3 = MemoryS3()
        self.accept_gold("gold-001", self.candidate_gold)

    def accept_gold(self, run_id, gold_dir):
        """Store a local gold build as an accepted gold run with its SUCCESS.json."""
        request = dict(run_id=run_id, dataset="gold", manifest_uri=f"s3://raw/uploads/{run_id}/request.json",
                       manifest_version="1", manifest_sha256="0" * 64)
        attempt = str(uuid4())
        output = worker.attempt_location(request, attempt, "cleaned")
        outputs = {}
        for name in ("rep_features", "rep_baselines", "participant_splits"):
            uri = worker.output_uri(output, "gold", name)
            self.s3.put_object(*worker.split_uri(uri), Body=(gold_dir / f"{name}.parquet").read_bytes())
            outputs[name] = worker.object_info(self.s3, uri)
        report = dict(request=request, attempt_id=attempt, outputs=outputs, verified=True,
                      summary={"gold_run_id": gold_dir.name}, image="pinned")
        worker.put_json(self.s3, *worker.split_uri(output + "/verified.json"), report)
        worker.record_success(self.s3, request, attempt, output)

    def prepared(self, run_id="train-001"):
        files = workflow.prepare_training_inputs(self.experiment, self.baseline, self.manifest,
                                                 gold_base=self.gold_base, reports_dir=self.root / "reports")
        gold_run = workflow.accepted_reference(self.s3, STORAGE, "gold-001", "gold")
        request = workflow.prepare(self.s3, STORAGE, "training", run_id, files,
                                   {"gold_run": gold_run, "n_bootstrap": 20, "seed": 490})
        manifest = training.load_manifest(self.s3, request, "raw", "cleaned")
        attempt = str(uuid4())
        return request, manifest, attempt, worker.attempt_location(request, attempt, "cleaned")

    def test_trains_evaluates_gates_and_publishes(self):
        request, manifest, attempt, output = self.prepared()
        training.process(self.s3, request, manifest, attempt, output)
        training.verify(self.s3, request, manifest, attempt, output)
        record = worker.record_success(self.s3, request, attempt, output)
        summary = record["summary"]
        self.assertEqual(summary["gold_run_id"], self.candidate_gold.name)
        self.assertTrue(summary["gate"]["passed"])  # same data and protocol as the baseline
        self.assertEqual(summary["status"], "registered")
        self.assertEqual(summary["experiment"], "test_v1")
        self.assertTrue({"predictions", "model", "model_card", "eval", "export"} <= set(record["outputs"]))
        card_entry = record["outputs"]["model_card"]
        card = json.loads(self.s3.objects[worker.split_uri(card_entry["uri"])][0])
        self.assertEqual(card["artifacts"]["predictions"], "predictions.parquet")
        self.assertEqual(card["model_id"], summary["model_id"])

    def test_changed_artifact_is_rejected_before_verification(self):
        request, manifest, attempt, output = self.prepared()
        training.process(self.s3, request, manifest, attempt, output)
        self.s3.put_object(*worker.split_uri(worker.output_uri(output, "training", "model")), Body=b"tampered")
        with self.assertRaisesRegex(ValueError, "changed"):
            training.verify(self.s3, request, manifest, attempt, output)

    def test_prediction_for_the_wrong_split_role_is_not_verified(self):
        request, manifest, attempt, output = self.prepared()
        real_train = training.train

        def leaky_train(*args):
            paths = real_train(*args)
            table = pq.read_table(paths["predictions"])
            rows = table.to_pylist()
            index = next(i for i, row in enumerate(rows) if row["eval_role"] == "test")
            rows[index]["eval_role"] = "cv_validation"  # a test participant scored as if in CV
            pq.write_table(type(table).from_pylist(rows, schema=table.schema), paths["predictions"])
            return paths

        with patch.object(training, "train", leaky_train):
            training.process(self.s3, request, manifest, attempt, output)
        with self.assertRaisesRegex(ValueError, "belongs to a test participant"):
            training.verify(self.s3, request, manifest, attempt, output)
        self.assertNotIn(worker.split_uri(output + "/verified.json"), self.s3.objects)

    def test_upload_must_hold_one_consistent_baseline(self):
        files = workflow.prepare_training_inputs(self.experiment, self.baseline, self.manifest,
                                                 gold_base=self.gold_base, reports_dir=self.root / "reports")
        self.assertEqual(training.source_files(self.stage(files)), set(files))
        extra = {**files, "baseline/predictions/20250101T000000Z.parquet": self.baseline}
        with self.assertRaisesRegex(ValueError, "exactly one baseline/predictions"):
            training.source_files(self.stage(extra))
        with self.assertRaisesRegex(ValueError, "Missing training inputs"):
            workflow.prepare_training_inputs(self.experiment, self.baseline, self.manifest,
                                             gold_base=self.gold_base, reports_dir=self.root / "missing")

    def stage(self, files):
        root = Path(tempfile.mkdtemp(dir=self.root))
        for relative, path in files.items():
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_bytes(path.read_bytes())
        return root

    def test_training_run_ids_and_inputs_are_checked(self):
        with self.assertRaisesRegex(ValueError, "start with train-"):
            workflow.prepare(self.s3, STORAGE, "training", "model-001", {"experiment.json": self.experiment})
        with self.assertRaisesRegex(ValueError, "gold-001 is not a frontend run"):
            workflow.accepted_reference(self.s3, STORAGE, "gold-001", "frontend")


if __name__ == "__main__":
    unittest.main()
