"""Silver-to-gold workflow contracts on synthetic silver data; all S3 interactions stay in memory."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import pyarrow.parquet as pq

from infra.scripts import workflow
from infra.worker import gold_worker as gold, workflow_worker as worker
from infra.tests.test_workflow import MemoryS3
from data_pipeline.tests.gold_fixtures import write_silver


STORAGE = SimpleNamespace(raw_bucket="raw", cleaned_bucket="cleaned")


class GoldWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.s3 = MemoryS3()
        self.tmp = tempfile.TemporaryDirectory()
        self.accept_silver("clinical-001", "clinical", n_participants=5)
        self.accept_silver("youtube-001", "youtube", n_participants=2, reps=2, single_class=True)

    def tearDown(self):
        self.tmp.cleanup()

    def accept_silver(self, run_id, dataset, **options):
        """Store synthetic silver tables as an accepted attempt with its SUCCESS.json."""
        folder, _ = worker.output_tables(dataset)
        local = write_silver(Path(self.tmp.name) / run_id, folder, prefix="ui-prmd" if dataset == "clinical" else folder, **options)
        request = dict(run_id=run_id, dataset=dataset, manifest_uri=f"s3://raw/uploads/{run_id}/request.json",
                       manifest_version="1", manifest_sha256="0" * 64)
        attempt = str(uuid4())
        output = worker.attempt_location(request, attempt, "cleaned")
        outputs = {}
        for name in ("recordings", "pose_frames", "rep_annotations"):
            uri = f"{output}/{folder}/{name}.parquet"
            self.s3.put_object(*worker.split_uri(uri), Body=(local / f"{name}.parquet").read_bytes())
            outputs[name] = worker.object_info(self.s3, uri)
        report = dict(request=request, attempt_id=attempt, outputs=outputs, verified=True, summary={}, image="pinned")
        worker.put_json(self.s3, *worker.split_uri(output + "/verified.json"), report)
        worker.record_success(self.s3, request, attempt, output)

    def run_gold(self, run_id, silver_runs=("clinical-001", "youtube-001"), previous=None, **options):
        request = workflow.prepare_gold(self.s3, STORAGE, run_id, list(silver_runs), previous, **options)
        manifest = gold.load_manifest(self.s3, request, "raw", "cleaned")
        attempt = str(uuid4())
        output = worker.attempt_location(request, attempt, "cleaned")
        gold.process(self.s3, request, manifest, attempt, output)
        gold.verify(self.s3, request, manifest, attempt, output)
        return worker.record_success(self.s3, request, attempt, output)

    def table(self, record, name):
        entry = record["outputs"][name]
        content = self.s3.objects[worker.split_uri(entry["uri"])][int(entry["version_id"]) - 1]
        path = Path(self.tmp.name) / f"{uuid4()}.parquet"
        path.write_bytes(content)
        return pq.read_table(path).to_pylist()

    def test_end_to_end_publishes_verified_gold_tables(self):
        record = self.run_gold("gold-001")
        self.assertEqual(set(record["outputs"]), {"rep_features", "rep_baselines", "participant_splits", "movement_features"})
        self.assertTrue(all("/gold/" in entry["uri"] for entry in record["outputs"].values()))
        summary = record["summary"]
        self.assertEqual(summary["rows"], {"rep_features": 5 * 4 + 2 * 2, "rep_baselines": 7, "participant_splits": 7,
                                           "movement_features": 5 * 4 + 2 * 2})
        self.assertEqual(summary["datasets"]["ui_prmd"]["split_roles"], {"test": 2, "train_pool": 3})
        self.assertEqual(summary["datasets"]["youtube"]["split_roles"], {"test": 2})
        self.assertEqual(summary["carried_forward_participants"], 0)
        features = self.table(record, "rep_features")
        self.assertEqual({row["gold_run_id"] for row in features}, {summary["gold_run_id"]})

    def youtube_manifest(self, sources=()):
        path = Path(self.tmp.name) / f"{uuid4()}.json"
        path.write_text(json.dumps({"sources": list(sources)}), encoding="utf-8")
        return path

    def test_movement_sidecar_covers_every_gold_rep(self):
        record = self.run_gold("gold-001")
        keys = {(row["recording_id"], row["rep_index"]) for row in self.table(record, "rep_features")}
        sidecar = self.table(record, "movement_features")
        self.assertEqual({(row["recording_id"], row["rep_index"]) for row in sidecar}, keys)
        self.assertEqual(len(sidecar), len(keys))

    def test_synthetic_faults_come_from_train_pool_reps_and_are_pinned(self):
        # Eight reps per person: four correct, three of them reference reps that are never perturbed.
        self.accept_silver("clinical-big", "clinical", n_participants=5, reps=8)
        settings = {"faults": ["trunk_lean", "stance_wide"], "per_fault": 1, "seed": 490}
        record = self.run_gold("gold-syn", ("clinical-big",), synthetic=settings,
                               youtube_manifest=self.youtube_manifest())
        manifest, _ = worker.get_json(self.s3, "raw", "uploads/gold-syn/request.json")
        self.assertEqual(manifest["synthetic"], settings)
        self.assertEqual([entry["path"] for entry in manifest["files"]], ["youtube_manifest.json"])
        self.assertIn("synthetic_train_pool", record["outputs"])
        roles = {row["participant_id"]: row["split_role"] for row in self.table(record, "participant_splits")}
        synthetic = self.table(record, "synthetic_train_pool")
        self.assertTrue(synthetic)
        self.assertEqual({roles[row["participant_id"]] for row in synthetic}, {"train_pool"})
        self.assertEqual(set(record["summary"]["synthetic_faults"]), {row["synthetic_fault"] for row in synthetic})

    def test_synthetic_settings_and_files_are_checked(self):
        for settings, message in (({"faults": ["too_fast"], "per_fault": 1, "seed": 0}, "faults"),
                                  ({"faults": ["trunk_lean"], "per_fault": 0, "seed": 0}, "per_fault"),
                                  ({"faults": ["trunk_lean"]}, "exactly these fields")):
            with self.subTest(settings=settings), self.assertRaisesRegex(ValueError, message):
                workflow.prepare_gold(self.s3, STORAGE, "gold-bad", ["clinical-001"], synthetic=settings,
                                      youtube_manifest=self.youtube_manifest())
        self.assertFalse([key for _, key in self.s3.objects if key.startswith("uploads/gold-bad/")])
        request = workflow.prepare_gold(self.s3, STORAGE, "gold-syn", ["clinical-001"],
                                        synthetic={"faults": ["trunk_lean"], "per_fault": 1, "seed": 0},
                                        youtube_manifest=self.youtube_manifest())
        original, _ = worker.get_json(self.s3, "raw", "uploads/gold-syn/request.json")
        for change in (lambda m: m.pop("synthetic"),
                       lambda m: m.update(synthetic=None),  # files without synthetic faults
                       lambda m: m.update(files=[]),
                       lambda m: m["files"][0].update(path="other.json"),
                       lambda m: m.update(raw_uri="s3://raw/datasets/x")):
            manifest = deepcopy(original)
            change(manifest)
            content = worker.json_bytes(manifest)
            version = self.s3.put_object(Bucket="raw", Key="uploads/gold-syn/request.json", Body=content)["VersionId"]
            changed = {**request, "manifest_version": version, "manifest_sha256": hashlib.sha256(content).hexdigest()}
            with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                gold.load_manifest(self.s3, changed, "raw", "cleaned")

    def test_gold_accepts_both_kinecal_cohorts(self):
        self.accept_silver("kinecal-001", "kinecal", n_participants=4, single_class=True)
        self.accept_silver("kinecal-fallers-001", "kinecal_fallers", n_participants=2, single_class=True)
        record = self.run_gold("gold-kinecal", ("clinical-001", "kinecal-001", "kinecal-fallers-001"))
        datasets = record["summary"]["datasets"]
        self.assertEqual(datasets["kinecal"]["split_roles"], {"test": 2, "train_pool": 2})
        self.assertEqual(datasets["kinecal_fallers"]["split_roles"], {"test": 2})

    def test_previous_gold_run_keeps_every_split_role(self):
        first = self.run_gold("gold-001")
        self.accept_silver("clinical-002", "clinical", n_participants=8)
        second = self.run_gold("gold-002", ("clinical-002", "youtube-001"), previous="gold-001")
        old = {row["participant_id"]: row for row in self.table(first, "participant_splits")}
        new = {row["participant_id"]: row for row in self.table(second, "participant_splits")}
        self.assertTrue(all(new[pid] == row for pid, row in old.items()))
        self.assertEqual(len(new), len(old) + 3)
        self.assertEqual(second["summary"]["carried_forward_participants"], len(old))

    def test_changed_gold_output_is_rejected_before_verification(self):
        request = workflow.prepare_gold(self.s3, STORAGE, "gold-001", ["clinical-001", "youtube-001"])
        manifest = gold.load_manifest(self.s3, request, "raw", "cleaned")
        attempt = str(uuid4())
        output = worker.attempt_location(request, attempt, "cleaned")
        gold.process(self.s3, request, manifest, attempt, output)
        self.s3.put_object(*worker.split_uri(output + "/gold/rep_features.parquet"), Body=b"tampered")
        with self.assertRaisesRegex(ValueError, "changed"):
            gold.verify(self.s3, request, manifest, attempt, output)
        self.assertNotIn(worker.split_uri(output + "/verified.json"), self.s3.objects)

    def test_output_that_differs_from_recomputation_is_not_verified(self):
        request = workflow.prepare_gold(self.s3, STORAGE, "gold-001", ["clinical-001", "youtube-001"])
        manifest = gold.load_manifest(self.s3, request, "raw", "cleaned")
        attempt = str(uuid4())
        output = worker.attempt_location(request, attempt, "cleaned")
        build = gold.build_gold
        with patch.object(gold, "build_gold", lambda root, m, now: build(root, {**m, "n_test_participants": 1}, now)):
            gold.process(self.s3, request, manifest, attempt, output)
        with self.assertRaisesRegex(ValueError, "participant_splits differs"):
            gold.verify(self.s3, request, manifest, attempt, output)
        self.assertNotIn(worker.split_uri(output + "/verified.json"), self.s3.objects)

    def test_manifest_requires_pinned_accepted_inputs_and_explicit_split_choice(self):
        request = workflow.prepare_gold(self.s3, STORAGE, "gold-001", ["clinical-001", "youtube-001"])
        original, _ = worker.get_json(self.s3, "raw", "uploads/gold-001/request.json")
        for change in (lambda m: m.pop("previous_gold"),
                       lambda m: m.update(silver_runs=[]),
                       lambda m: m["silver_runs"].append(m["silver_runs"][0]),
                       lambda m: m["silver_runs"][0].update(uri="s3://cleaned/runs/other/SUCCESS.json"),
                       lambda m: m["silver_runs"][0].update(version_id="null"),
                       lambda m: m.update(split_seed=True),
                       lambda m: m.update(n_test_participants=0)):
            manifest = deepcopy(original)
            change(manifest)
            content = worker.json_bytes(manifest)
            version = self.s3.put_object(Bucket="raw", Key="uploads/gold-001/request.json", Body=content)["VersionId"]
            changed = {**request, "manifest_version": version, "manifest_sha256": hashlib.sha256(content).hexdigest()}
            with self.subTest(manifest=manifest), self.assertRaises(ValueError):
                gold.load_manifest(self.s3, changed, "raw", "cleaned")

    def test_inputs_must_be_unchanged_accepted_runs_of_distinct_datasets(self):
        with self.assertRaisesRegex(ValueError, "not a gold run"):
            workflow.prepare_gold(self.s3, STORAGE, "gold-001", ["clinical-001"], previous_run="youtube-001")
        self.accept_silver("clinical-002", "clinical", n_participants=3)
        request = workflow.prepare_gold(self.s3, STORAGE, "gold-002", ["clinical-001", "clinical-002"])
        manifest = gold.load_manifest(self.s3, request, "raw", "cleaned")
        with self.assertRaisesRegex(ValueError, "one accepted run per silver dataset"):
            with gold.staged_inputs(self.s3, manifest, "cleaned"):
                self.fail("Two runs of one dataset must not be staged")
        request = workflow.prepare_gold(self.s3, STORAGE, "gold-003", ["clinical-001"])
        manifest = gold.load_manifest(self.s3, request, "raw", "cleaned")
        manifest["silver_runs"][0]["sha256"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "changed"):
            with gold.staged_inputs(self.s3, manifest, "cleaned"):
                self.fail("A changed success record must not be staged")

    def test_gold_and_silver_run_ids_do_not_share_a_namespace(self):
        base = dict(manifest_uri="s3://raw/uploads/x/request.json", manifest_version="1", manifest_sha256="0" * 64)
        for run_id, dataset in (("gold-001", "clinical"), ("clinical-001", "gold")):
            with self.subTest(run_id=run_id), self.assertRaisesRegex(ValueError, "gold-"):
                worker.validate_request(dict(base, run_id=run_id, dataset=dataset))
        with self.assertRaisesRegex(ValueError, "gold-"):
            workflow.prepare_gold(self.s3, STORAGE, "silver-like", ["clinical-001"])

    def test_cli_requires_an_explicit_split_choice(self):
        for argv in (["prepare", "gold", "--run-id", "gold-1", "--request-file", "r.json", "--silver-runs", "c"],
                     ["prepare", "gold", "--run-id", "gold-1", "--request-file", "r.json", "--fresh-split"],
                     ["prepare", "clinical", "--run-id", "c-1", "--request-file", "r.json", "--fresh-split"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), patch("sys.stderr"):
                workflow.main(argv)

    def test_state_machine_template_renders_single_and_multiple_dataset_rules(self):
        path = Path(__file__).parents[1] / "modules/workflow/workflow.asl.json.tftpl"
        template = path.read_text().replace("${subnet_ids}", '["subnet-a"]')
        for placeholder in ("execution", "timeouts.process", "timeouts.verify", "timeouts.record"):
            template = template.replace("${" + placeholder + "}", "600")
        for datasets in (["gold"], ["clinical", "youtube"]):
            choices = [{"Variable": "$.dataset", "StringEquals": dataset} for dataset in datasets]
            rule = json.dumps(choices[0] if len(choices) == 1 else {"Or": choices})
            conditions = json.loads(template.replace("${dataset_rule}", rule))["States"]["ValidateRequest"]["Choices"][0]["And"]
            self.assertEqual(conditions[-1], json.loads(rule))


if __name__ == "__main__":
    unittest.main()
