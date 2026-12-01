"""Training workflow contracts on synthetic gold; all S3 interactions stay in memory."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from infra.scripts import workflow
from infra.tests.test_workflow import MemoryS3
from infra.worker import training_worker as training, workflow_worker as worker
import pyarrow.parquet as pq

from data_pipeline.gold import run_gold
from data_pipeline.shared.config import GoldConfig
from data_pipeline.shared.movement_features import measure_silver
from data_pipeline.synthetic import run as make_synthetic
from data_pipeline.tests.gold_fixtures import write_silver


STORAGE = SimpleNamespace(raw_bucket="raw", cleaned_bucket="cleaned")
# Small and fast: the synthetic "clinic" source is both fitted and the selection headline.
RECIPE = {"train_sources": ["clinic"], "selection_source": "clinic", "fit_assumed_normal": False,
          "model": "logistic", "feature_set": "form", "seed": 490, "synthetic_weight": None}


class TrainingWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.tmp.name)
        # Ten reps per person: three correct references, then a mix of correct and incorrect reps.
        write_silver(root / "silver", "clinic", n_participants=6, reps=10)
        write_silver(root / "silver", "web", n_participants=2, reps=6, single_class=True)
        config = GoldConfig(str(root / "silver"), str(root / "gold"), 490, 2)
        cls.gold = Path(run_gold(config, now=datetime(2026, 1, 2, tzinfo=timezone.utc))["rep_features"]).parent
        cls.manifest = root / "youtube_manifest.json"
        cls.manifest.write_text(json.dumps({"sources": []}), encoding="utf-8")
        # What cloud gold adds for kinecal-v4: the movement sidecar and train-pool synthetic faults.
        keys = pq.read_table(cls.gold / "rep_features.parquet", columns=["recording_id", "rep_index"]).to_pylist()
        sidecar, _ = measure_silver(root / "silver", [(row["recording_id"], row["rep_index"]) for row in keys])
        pq.write_table(sidecar, cls.gold / "movement_features.parquet")
        make_synthetic(cls.gold, root / "silver", cls.gold / "synthetic_train_pool.parquet",
                       faults=("trunk_lean", "stance_wide"), per_fault=1, manifest=cls.manifest)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.s3 = MemoryS3()
        self.accept_gold("gold-001", self.gold)

    def accept_gold(self, run_id, gold_dir, extra=()):
        """Store a local gold build as an accepted gold run with its SUCCESS.json; extra names the
        movement_features and synthetic_train_pool outputs a newer gold run also has."""
        request = dict(run_id=run_id, dataset="gold", manifest_uri=f"s3://raw/uploads/{run_id}/request.json",
                       manifest_version="1", manifest_sha256="0" * 64)
        attempt = str(uuid4())
        output = worker.attempt_location(request, attempt, "cleaned")
        outputs = {}
        for name in ("rep_features", "rep_baselines", "participant_splits", *extra):
            uri = worker.output_uri(output, "gold", name)
            self.s3.put_object(*worker.split_uri(uri), Body=(gold_dir / f"{name}.parquet").read_bytes())
            outputs[name] = worker.object_info(self.s3, uri)
        report = dict(request=request, attempt_id=attempt, outputs=outputs, verified=True,
                      summary={"gold_run_id": gold_dir.name}, image="pinned")
        worker.put_json(self.s3, *worker.split_uri(output + "/verified.json"), report)
        worker.record_success(self.s3, request, attempt, output)

    def prepared(self, run_id="train-001", recipe=RECIPE, baseline=None, gold_run="gold-001"):
        request = workflow.prepare_training(self.s3, STORAGE, run_id, gold_run, dict(recipe),
                                            baseline_run_id=baseline, youtube_manifest=self.manifest)
        manifest = training.load_manifest(self.s3, request, "raw", "cleaned")
        attempt = str(uuid4())
        return request, manifest, attempt, worker.attempt_location(request, attempt, "cleaned")

    def test_trains_verifies_by_retraining_and_publishes(self):
        request, manifest, attempt, output = self.prepared()
        training.process(self.s3, request, manifest, attempt, output)
        training.verify(self.s3, request, manifest, attempt, output)
        record = worker.record_success(self.s3, request, attempt, output)
        summary = record["summary"]
        self.assertEqual(summary["gold_run_id"], self.gold.name)
        self.assertEqual(summary["trainer"], "form_analysis")
        self.assertEqual(summary["exercise_id"], "sit_to_stand")
        self.assertEqual(summary["selected_model"], "logistic")
        self.assertEqual(summary["train_sources"], ["clinic"])
        self.assertEqual(set(record["outputs"]),
                         {"model", "report", "report_md", "test", "example_input", "cv_logistic"})
        report_entry = record["outputs"]["report"]
        report = json.loads(self.s3.objects[worker.split_uri(report_entry["uri"])][0])
        self.assertEqual(report["input_sha256"]["rep_features.parquet"], training.sha256(self.gold / "rep_features.parquet"))

    def test_stance_arm_features_and_gold_synthetic_faults_train_and_verify(self):
        self.accept_gold("gold-002", self.gold, extra=("movement_features", "synthetic_train_pool"))
        recipe = {**RECIPE, "feature_set": "form_stance_arm", "synthetic_weight": 0.3}
        request, manifest, attempt, output = self.prepared(recipe=recipe, gold_run="gold-002")
        training.process(self.s3, request, manifest, attempt, output)
        training.verify(self.s3, request, manifest, attempt, output)
        record = worker.record_success(self.s3, request, attempt, output)
        self.assertEqual(record["summary"]["feature_set"], "form_stance_arm")
        report = json.loads(self.s3.objects[worker.split_uri(record["outputs"]["report"]["uri"])][0])
        self.assertEqual(report["synthetic_training"]["sha256"], training.sha256(self.gold / "synthetic_train_pool.parquet"))
        self.assertEqual(report["input_sha256"]["movement_features.parquet"],
                         training.sha256(self.gold / "movement_features.parquet"))
        self.assertGreater(report["counts"]["synthetic_fitted_reps"], 0)

    def test_recipes_needing_the_sidecar_or_synthetic_faults_refuse_older_gold(self):
        for change, table in (({"feature_set": "form_stance_arm"}, "movement_features"),
                              ({"synthetic_weight": 0.3}, "synthetic_train_pool")):
            request, manifest, _, _ = self.prepared(run_id=f"train-{table.replace('_', '-')}", recipe={**RECIPE, **change})
            with self.subTest(table=table), self.assertRaisesRegex(ValueError, f"{table}.*new gold run"):
                with training.staged_inputs(self.s3, manifest, "cleaned"):
                    self.fail("A recipe must not train without the gold tables it needs")

    def test_auto_model_publishes_every_estimators_cv_table(self):
        request, manifest, attempt, output = self.prepared(recipe={**RECIPE, "model": "auto"})
        training.process(self.s3, request, manifest, attempt, output)
        training.verify(self.s3, request, manifest, attempt, output)
        receipt, _ = worker.get_json(self.s3, *worker.split_uri(output + "/processed.json"))
        self.assertTrue({"cv_logistic", "cv_boosted_trees"} <= set(receipt["outputs"]))

    def test_changed_output_is_rejected_before_verification(self):
        request, manifest, attempt, output = self.prepared()
        training.process(self.s3, request, manifest, attempt, output)
        self.s3.put_object(*worker.split_uri(worker.output_uri(output, "training", "model")), Body=b"tampered")
        with self.assertRaisesRegex(ValueError, "changed"):
            training.verify(self.s3, request, manifest, attempt, output)

    def test_outputs_that_a_retrain_does_not_reproduce_are_not_verified(self):
        request, manifest, attempt, output = self.prepared()
        real_train = training.train

        def edited_train(work, gold_run_id, manifest, out):
            paths = real_train(work, gold_run_id, manifest, out)
            if out.name == "model":  # processing only; the verification retrain stays honest
                text = paths["test"].read_text(encoding="utf-8").splitlines()
                paths["test"].write_text("\n".join([text[0], *reversed(text[1:])]) + "\n", encoding="utf-8")
            return paths

        with patch.object(training, "train", edited_train):
            training.process(self.s3, request, manifest, attempt, output)
        with self.assertRaisesRegex(ValueError, "test differs from a retrain"):
            training.verify(self.s3, request, manifest, attempt, output)
        self.assertNotIn(worker.split_uri(output + "/verified.json"), self.s3.objects)

    def test_report_must_name_the_pinned_inputs(self):
        request, manifest, attempt, output = self.prepared()
        with training.staged_inputs(self.s3, manifest, "cleaned") as (work, gold_run_id):
            accepted = training.train(work, gold_run_id, manifest, work / "model")
            recomputed = training.train(work, gold_run_id, manifest, work / "recheck")
            training.check_training(work, gold_run_id, accepted, recomputed, manifest)
            for paths in (accepted, recomputed):
                report = json.loads(paths["report"].read_text(encoding="utf-8"))
                report["manifest_sha256"] = "0" * 64
                paths["report"].write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "pinned gold tables and manifest"):
                training.check_training(work, gold_run_id, accepted, recomputed, manifest)

    def test_invalid_recipes_are_refused_before_any_upload(self):
        for change, message in (({"model": "rules_v1"}, "estimator"), ({"feature_set": "pose"}, "feature_set"), ({"synthetic_weight": 1}, "synthetic_weight"),
                                ({"train_sources": []}, "train_sources"), ({"seed": -1}, "seed"),
                                ({"fit_assumed_normal": "yes"}, "fit_assumed_normal")):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                workflow.prepare_training(self.s3, STORAGE, "train-bad", "gold-001", {**RECIPE, **change},
                                          baseline_run_id=None, youtube_manifest=self.manifest)
        with self.assertRaisesRegex(ValueError, "Unknown exercise_id 'tandem_stance'"):
            workflow.prepare_training(self.s3, STORAGE, "train-bad", "gold-001", dict(RECIPE), baseline_run_id=None,
                                      exercise_id="tandem_stance", youtube_manifest=self.manifest)
        with self.assertRaisesRegex(ValueError, "exactly these fields"):
            workflow.prepare_training(self.s3, STORAGE, "train-bad", "gold-001", {**RECIPE, "extra": 1},
                                      baseline_run_id=None, youtube_manifest=self.manifest)
        with self.assertRaisesRegex(ValueError, "gate_tolerance"):
            workflow.prepare_training(self.s3, STORAGE, "train-bad", "gold-001", dict(RECIPE), baseline_run_id=None,
                                      youtube_manifest=self.manifest, gate_tolerance=2)
        with self.assertRaisesRegex(ValueError, "not a training run"):
            workflow.prepare_training(self.s3, STORAGE, "train-bad", "gold-001", dict(RECIPE),
                                      baseline_run_id="gold-001", youtube_manifest=self.manifest)
        self.accept("train-001")
        old_records = ((lambda *_: {"summary": {}}, "not the form_analysis trainer"),  # before the trainer field
                       (ValueError("Receipt must identify every output"), "not a usable training run"))
        for record, message in old_records:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message), \
                    patch("infra.worker.run_requests.read_success", side_effect=record):
                workflow.prepare_training(self.s3, STORAGE, "train-bad", "gold-001", dict(RECIPE),
                                          baseline_run_id="train-001", youtube_manifest=self.manifest)
        self.assertFalse([key for _, key in self.s3.objects if key.startswith("uploads/train-bad/")])

    def accept(self, run_id, baseline=None):
        request, manifest, attempt, output = self.prepared(run_id, baseline=baseline)
        training.process(self.s3, request, manifest, attempt, output)
        training.verify(self.s3, request, manifest, attempt, output)
        return request, manifest, attempt, output, worker.record_success(self.s3, request, attempt, output)

    def test_a_second_model_is_gated_against_the_frozen_baseline(self):
        first = self.accept("train-001")[-1]["summary"]
        self.assertEqual((first["status"], first["gate"]["reasons"]), ("registered", ["no baseline: first model"]))
        second = self.accept("train-002", baseline="train-001")[-1]["summary"]
        self.assertEqual(second["baseline_run"], "train-001")
        self.assertEqual(second["status"], "registered")  # same data and recipe as its baseline
        self.assertTrue(second["gate"]["checks"])

    def test_a_tampered_gate_is_not_verified(self):
        self.accept("train-001")
        request, manifest, attempt, output = self.prepared("train-002", baseline="train-001")
        real_gate = training.gate
        with patch.object(training, "gate", lambda *args: {**real_gate(*args), "passed": False}):
            training.process(self.s3, request, manifest, attempt, output)
        with self.assertRaisesRegex(ValueError, "gate differs"):
            training.verify(self.s3, request, manifest, attempt, output)

    def test_promote_copies_only_registered_runs(self):
        record = self.accept("train-001")[-1]
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "cloud-v1"
            provenance = workflow.promote(self.s3, STORAGE, "train-001", destination)
            names = worker.OUTPUT_FILES["training"][1]
            self.assertEqual({path.name for path in destination.iterdir()},
                             {names[name] for name in record["outputs"]} | {"cloud-run.json"})
            self.assertEqual(json.loads((destination / "cloud-run.json").read_text(encoding="utf-8")), provenance)
            self.assertEqual(provenance["gate"]["passed"], True)
            training.form_analysis("artifacts").load_model(destination / "model.joblib")
            with self.assertRaisesRegex(ValueError, "already exists"):
                workflow.promote(self.s3, STORAGE, "train-001", destination)
            real_gate = training.gate
            with patch.object(training, "gate", lambda *args: {**real_gate(*args), "passed": False}):
                self.accept("train-002", baseline="train-001")
            with self.assertRaisesRegex(ValueError, "rejected"):
                workflow.promote(self.s3, STORAGE, "train-002", Path(directory) / "cloud-v2")
            with self.assertRaisesRegex(ValueError, "not a training run"):
                workflow.promote(self.s3, STORAGE, "gold-001", Path(directory) / "cloud-v3")
            self.assertEqual(sorted(path.name for path in Path(directory).iterdir()), ["cloud-v1"])

    def test_gate_rules(self):
        base = {"test": {"ui_prmd": {"false_alarm_rate": 0.0, "incorrect_detection_rate": 0.5},
                         "kinecal": {"assumed_normal_flag_rate": 0.05}}}
        same = training.gate(base, base, 0.05)
        self.assertTrue(same["passed"])
        self.assertEqual(len(same["checks"]), 3)
        worse = {"test": {"ui_prmd": {"false_alarm_rate": 0.1, "incorrect_detection_rate": 0.5},
                          "kinecal": {"assumed_normal_flag_rate": 0.2}}}
        result = training.gate(worse, base, 0.05)
        self.assertFalse(result["passed"])
        self.assertEqual([reason.split()[:2] for reason in result["reasons"]],
                         [["kinecal", "assumed_normal_flag_rate"], ["ui_prmd", "false_alarm_rate"]])
        self.assertFalse(training.gate({"test": {}}, base, 0.05)["passed"])  # a metric the baseline had is gone
        self.assertFalse(training.gate(base, {"test": {}}, 0.05)["passed"])  # nothing to compare is not a pass

    def test_old_ladder_requests_are_refused(self):
        request = workflow.prepare(self.s3, STORAGE, "training", "train-ladder",
                                   workflow.prepare_training_inputs(self.manifest),
                                   {"gold_run": workflow.accepted_reference(self.s3, STORAGE, "gold-001", "gold"),
                                    "n_bootstrap": 20, "seed": 490})
        with self.assertRaisesRegex(ValueError, "form_analysis trainer"):
            training.load_manifest(self.s3, request, "raw", "cleaned")

    def test_default_recipe_is_the_apps_model(self):
        self.assertEqual(training.default_recipe(),
                         {"train_sources": ["ui_prmd", "kinecal"], "selection_source": "ui_prmd",
                          "fit_assumed_normal": True, "model": "logistic", "feature_set": "form_stance_arm",
                          "seed": 490, "synthetic_weight": 0.3})
        args = argparse.Namespace(train_sources=["ui_prmd"], selection_source=None, fit_assumed_normal=False,
                                  model="auto", seed=None, feature_set="form", synthetic_weight=None, no_synthetic=True)
        self.assertEqual(workflow.training_recipe(args),
                         {**training.default_recipe(), "train_sources": ["ui_prmd"], "fit_assumed_normal": False,
                          "model": "auto", "feature_set": "form", "synthetic_weight": None})

    def test_training_run_ids_and_inputs_are_checked(self):
        with self.assertRaisesRegex(ValueError, "start with train-"):
            workflow.prepare(self.s3, STORAGE, "training", "model-001", {"youtube_manifest.json": self.manifest})
        with self.assertRaisesRegex(ValueError, "gold-001 is not a frontend run"):
            workflow.accepted_reference(self.s3, STORAGE, "gold-001", "frontend")
        with self.assertRaisesRegex(ValueError, "Missing training input"):
            workflow.prepare_training_inputs(self.root / "missing.json")


if __name__ == "__main__":
    unittest.main()
