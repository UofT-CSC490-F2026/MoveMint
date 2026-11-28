"""The cloud chain: the laptop launcher and the cloud prepare step, with in-memory AWS."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError

from a2.infra.scripts import chain, workflow
from a2.infra.tests.test_workflow import MemoryS3
from a2.infra.worker import chain_worker, run_requests


STORAGE = SimpleNamespace(raw_bucket="raw", cleaned_bucket="cleaned")
RECIPE = {"train_sources": ["clinic"], "selection_source": "clinic", "fit_assumed_normal": False,
          "model": "logistic", "feature_set": "form", "seed": 490}


class S3(MemoryS3):
    def get_object(self, Bucket, Key, VersionId=None):
        if not self.objects.get((Bucket, Key)):
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return super().get_object(Bucket, Key, VersionId)

    def accept(self, run_id, dataset):
        record = {"status": "SUCCEEDED", "request": {"run_id": run_id, "dataset": dataset}}
        self.put_object("cleaned", f"runs/{run_id}/SUCCESS.json", json.dumps(record).encode())


class StepFunctions:
    """Executions finish on the first poll with the given status."""

    def __init__(self, status="SUCCEEDED", running=(), expire=0):
        self.status, self.started, self.expire = status, [], expire
        self.running = [{"name": f"{name}-0000abcd", "executionArn": f"arn:{name}"} for name in running]

    def start_execution(self, stateMachineArn, name, input):
        self.started.append(json.loads(input))
        return {"executionArn": f"arn:{name}"}

    def get_paginator(self, name):
        return SimpleNamespace(paginate=lambda **options: [{"executions": self.running}])

    def describe_execution(self, executionArn):
        if self.expire:
            self.expire -= 1
            raise ClientError({"Error": {"Code": "ExpiredTokenException"}}, "DescribeExecution")
        return {"status": self.status}


class Logs:
    def __init__(self, events=()):
        self.events = list(events)

    def get_paginator(self, name):
        return SimpleNamespace(paginate=lambda logGroupName, startTime: [
            {"events": [event for event in self.events if event["timestamp"] >= startTime]}])


def silver_request(run_id, dataset):
    return {"run_id": run_id, "dataset": dataset, "manifest_uri": f"s3://raw/uploads/{run_id}/request.json",
            "manifest_version": "1", "manifest_sha256": "0" * 64}


class LauncherTests(unittest.TestCase):
    """The laptop side: prepare silver, publish the chain request, start or attach."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s3, self.prepared = S3(), []
        self.manifest = Path(self.tmp.name) / "youtube.json"
        self.manifest.write_text(json.dumps({"sources": []}), encoding="utf-8")

        def fake_prepare(s3, storage, dataset, run_id, *rest):
            self.prepared.append(run_id)
            return silver_request(run_id, dataset)

        for name in ("prepare", "prepare_kinecal"):
            patcher = patch.object(workflow, name, fake_prepare)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ("prepare_clinical_inputs", "prepare_youtube_inputs"):
            patcher = patch.object(workflow, name, return_value={})
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(chain, "prepare_training_inputs", return_value={"youtube_manifest.json": self.manifest})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_chain(self, sfn, logs=None, **options):
        self.refreshes = 0

        def clients(refresh=False):
            self.refreshes += refresh
            return self.s3, sfn, logs or Logs()

        options = {"sources": ["kinecal"], "silver_runs": ["clinical-001"], "recipe": RECIPE, **options}
        return chain.run_chain(clients, STORAGE, name="sts", requests=Path(self.tmp.name),
                               settings=lambda dataset: {"state_machine_arn": f"sm:{dataset}", "log_group": "group"},
                               poll=0, sleep=lambda _: None, now=lambda: 0, **options)

    def chain_request(self):
        return json.loads(self.s3.objects[("raw", "uploads/chain-sts/request.json")][-1])

    def test_starts_the_cloud_chain_with_pending_silver_and_a_pinned_request(self):
        sfn = StepFunctions()
        result = self.run_chain(sfn, sources=["kinecal", "clinical"], silver_runs=["youtube-001"])
        self.assertEqual(result["silver"], ["sts-kinecal", "sts-clinical", "youtube-001"])
        (started,) = sfn.started
        self.assertEqual([request["run_id"] for request in started["silver"]], ["sts-kinecal", "sts-clinical"])
        self.assertEqual(started["manifest_uri"], "s3://raw/uploads/chain-sts/request.json")
        request = self.chain_request()
        self.assertEqual(request["gold"]["silver_runs"], ["sts-kinecal", "sts-clinical", "youtube-001"])
        self.assertEqual((request["gold"]["run_id"], request["training"]["run_id"]), ("gold-sts", "train-sts"))
        self.assertEqual(request["training"]["youtube_manifest"]["uri"],
                         "s3://raw/uploads/chain-sts/sources/youtube_manifest.json")

    def test_rerun_skips_accepted_silver_reuses_the_request_and_attaches_to_a_running_chain(self):
        self.run_chain(StepFunctions())
        self.s3.accept("sts-kinecal", "kinecal")
        sfn = StepFunctions(running=["chain-sts"])
        result = self.run_chain(sfn)
        self.assertEqual(sfn.started, [])  # attached, not restarted
        self.assertEqual(result["execution_arn"], "arn:chain-sts")
        self.assertEqual(self.prepared, ["sts-kinecal"])  # prepared once, then accepted
        self.assertEqual(len(self.s3.objects[("raw", "uploads/chain-sts/request.json")]), 1)

    def test_changed_options_under_the_same_name_are_refused(self):
        self.run_chain(StepFunctions())
        with self.assertRaisesRegex(ValueError, "different content"):
            self.run_chain(StepFunctions(), previous_gold="gold-000")

    def test_a_failed_chain_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "chain-sts FAILED"):
            self.run_chain(StepFunctions(status="FAILED"))
        self.assertEqual(self.run_chain(StepFunctions(status="FAILED"), block=False)["gold"], "gold-sts")

    def test_expired_credentials_are_renewed_or_reported(self):
        self.run_chain(StepFunctions(expire=1))
        self.assertGreater(self.refreshes, 2)
        with self.assertRaisesRegex(RuntimeError, "aws login"):
            self.run_chain(StepFunctions(expire=10))

    def test_a_failing_credential_refresh_keeps_waiting_then_explains(self):
        sfn = StepFunctions(expire=10)

        def clients(refresh=False):
            if refresh and sfn.started:  # renewal breaks only after the chain is running
                raise subprocess.CalledProcessError(254, ["aws", "sts", "get-caller-identity"])
            return self.s3, sfn, Logs()

        with self.assertRaisesRegex(RuntimeError, "keeps running in AWS"):
            chain.run_chain(clients, STORAGE, name="sts", sources=["kinecal"], recipe=RECIPE,
                            requests=Path(self.tmp.name), poll=0, sleep=lambda _: None, now=lambda: 0,
                            settings=lambda dataset: {"state_machine_arn": f"sm:{dataset}"})

    def test_refresh_asks_the_login_session_not_the_expired_bridged_credentials(self):
        from a2.infra.scripts import s3_runtime

        seen = []

        def cli(*args, env=None):
            seen.append(env)
            return {"AccessKeyId": "fresh", "SecretAccessKey": "secret", "SessionToken": "token"}

        with patch.dict("os.environ", {"AWS_ACCESS_KEY_ID": "expired", "AWS_SECRET_ACCESS_KEY": "expired",
                                       "AWS_SESSION_TOKEN": "expired"}), \
                patch.object(s3_runtime, "command_json", side_effect=cli):
            s3_runtime.refresh_credentials("us-east-2")
            self.assertEqual(os.environ["AWS_ACCESS_KEY_ID"], "fresh")
        self.assertEqual(len(seen), 2)
        self.assertTrue(all(env is not None and not set(env) & set(s3_runtime.BRIDGED) for env in seen))

    def test_worker_log_lines_are_printed_while_waiting(self):
        logs = Logs([{"timestamp": 5, "logStreamName": "process/worker/abc", "message": "Fetched 1000/2000 frames\n"}])
        with patch("builtins.print") as printed:
            self.run_chain(StepFunctions(), logs=logs)
        self.assertIn("  [process] Fetched 1000/2000 frames", [call.args[0] for call in printed.call_args_list])

    def test_names_and_sources_are_checked(self):
        with self.assertRaisesRegex(ValueError, "--name"):
            chain.run_chain(lambda refresh=False: (self.s3, StepFunctions(), Logs()), STORAGE, name="chain-x",
                            sources=["kinecal"], recipe=RECIPE, settings=dict)
        with self.assertRaisesRegex(ValueError, "Sources"):
            self.run_chain(StepFunctions(), sources=[], silver_runs=[])
        self.s3.accept("sts-kinecal", "clinical")
        with self.assertRaisesRegex(ValueError, "accepted clinical run"):
            self.run_chain(StepFunctions())

    def test_s3_sources_are_pinned_instead_of_uploaded(self):
        with patch.object(workflow, "prepare_from_s3", side_effect=lambda s3, storage, dataset, run_id, prefix:
                          {**silver_request(run_id, dataset), "prefix": prefix}) as pinned:
            sfn = StepFunctions()
            self.run_chain(sfn, sources=["clinical", "kinecal"], s3_sources={"clinical": "datasets/ui_prmd/v1"})
        pinned.assert_called_once()
        self.assertEqual(self.prepared, ["sts-kinecal"])  # only KINECAL went through the usual path
        self.assertEqual(sfn.started[0]["silver"][0]["prefix"], "datasets/ui_prmd/v1")

    def test_cli_requires_split_and_baseline_choices(self):
        with self.assertRaises(SystemExit), patch("sys.stderr"):
            workflow.main(["run", "--name", "sts", "--sources", "kinecal", "--fresh-split"])
        with self.assertRaises(SystemExit), patch("sys.stderr"):  # an S3 source must also be a --sources entry
            workflow.main(["run", "--name", "sts", "--sources", "kinecal", "--fresh-split", "--no-baseline",
                           "--s3-sources", "clinical=datasets/ui_prmd/v1"])


class PrepareStepTests(unittest.TestCase):
    """The cloud side: write the gold and training requests once the stage before is accepted."""

    def setUp(self):
        self.s3 = S3()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for run_id in ("sts-kinecal", "clinical-001"):
            self.s3.accept(run_id, "kinecal" if run_id.endswith("kinecal") else "clinical")
        manifest = Path(self.tmp.name) / "youtube.json"
        manifest.write_text(json.dumps({"sources": []}), encoding="utf-8")
        with patch.object(chain, "prepare_training_inputs", return_value={"youtube_manifest.json": manifest}):
            self.reference = chain.publish_chain(
                self.s3, STORAGE, "chain-sts",
                {"run_id": "gold-sts", "silver_runs": ["sts-kinecal", "clinical-001"], "previous_gold": None,
                 "split_seed": 490, "n_test": 2},
                {"run_id": "train-sts", "recipe": RECIPE, "exercise_id": "sit_to_stand", "baseline_run": None,
                 "gate_tolerance": 0.05})

    def run_step(self, step):
        reference = self.reference
        return chain_worker.run(self.s3, STORAGE, step, reference["manifest_uri"], reference["manifest_version"],
                                reference["manifest_sha256"])

    def test_gold_request_pins_the_accepted_silver_runs(self):
        reference = self.run_step("prepare-gold")
        self.assertFalse(reference["accepted"])
        manifest = json.loads(self.s3.objects[("raw", "uploads/gold-sts/request.json")][-1])
        self.assertEqual([run["run_id"] for run in manifest["silver_runs"]], ["sts-kinecal", "clinical-001"])
        stored = json.loads(self.s3.objects[("raw", "uploads/chain-sts/requests/gold.json")][-1])
        self.assertEqual(stored, reference)

    def test_a_retried_step_reuses_its_identical_request(self):
        first = self.run_step("prepare-gold")
        self.s3.objects.pop(("raw", "uploads/chain-sts/requests/gold.json"))  # died before writing its reference
        self.assertEqual(self.run_step("prepare-gold"), first)
        self.assertEqual(len(self.s3.objects[("raw", "uploads/gold-sts/request.json")]), 1)

    def test_an_accepted_run_is_marked_and_skipped(self):
        self.s3.accept("gold-sts", "gold")
        self.assertEqual(self.run_step("prepare-gold"), {"accepted": True, "request": None})

    def test_training_request_pins_gold_and_the_chain_manifest(self):
        self.s3.accept("gold-sts", "gold")
        reference = self.run_step("prepare-training")
        manifest = json.loads(self.s3.objects[("raw", "uploads/train-sts/request.json")][-1])
        self.assertEqual(manifest["gold_run"]["run_id"], "gold-sts")
        self.assertEqual(manifest["recipe"], RECIPE)
        self.assertEqual(reference["request"]["dataset"], "training")

    def test_a_tampered_chain_request_is_refused(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            chain_worker.run(self.s3, STORAGE, "prepare-gold", self.reference["manifest_uri"],
                             self.reference["manifest_version"], "0" * 64)
        with self.assertRaisesRegex(ValueError, "uploads/chain-"):
            chain_worker.run(self.s3, STORAGE, "prepare-gold", "s3://raw/uploads/gold-sts/request.json", "1", "0" * 64)

    def test_seeded_objects_are_pinned_from_their_stored_checksum_without_downloading(self):
        source = Path(self.tmp.name) / "positions.txt"
        source.write_bytes(b"positions")
        provenance = {"dataset": "clinical", "source": "UI-PRMD", "git_commit": "abc"}
        first = run_requests.seed(self.s3, STORAGE, "datasets/ui_prmd/v1", {"Kinect/Positions/a.txt": source}, provenance)
        again = run_requests.seed(self.s3, STORAGE, "datasets/ui_prmd/v1", {"Kinect/Positions/a.txt": source}, provenance)
        self.assertEqual(again, first)  # a rerun reuses the copy and its record
        record = json.loads(self.s3.objects[("raw", "datasets/ui_prmd/v1.seed.json")][-1])
        self.assertEqual((record["git_commit"], record["files"][0]["path"]), ("abc", "Kinect/Positions/a.txt"))
        with patch.object(self.s3, "get_object", side_effect=AssertionError("downloaded")):
            entry = run_requests.pin_object(self.s3, "raw", "datasets/ui_prmd/v1/Kinect/Positions/a.txt")
        self.assertEqual(entry, {"version_id": "1", "size": 9,
                                 "sha256": hashlib.sha256(b"positions").hexdigest()})
        with self.assertRaisesRegex(ValueError, "datasets/"):
            run_requests.seed(self.s3, STORAGE, "uploads/x", {"a.txt": source}, provenance)

    def test_seed_provenance_names_the_commit_and_refuses_uncommitted_copies(self):
        files = workflow.prepare_clinical_inputs()
        record = workflow.seed_provenance("clinical", files)
        self.assertRegex(record["git_commit"], r"^[0-9a-f]{40}$")
        self.assertIn("PMC5773117", record["source_url"])
        def git(command, **options):  # every file tracked, one with an uncommitted change
            return SimpleNamespace(stdout="\0".join(map(str, files.values())) if command[1] == "ls-files"
                                   else " M changed.txt\n")

        with patch("subprocess.run", side_effect=git):
            with self.assertRaisesRegex(ValueError, "uncommitted"):
                workflow.seed_provenance("clinical", files)

    def test_an_accepted_runs_sources_are_copied_inside_s3_with_their_checksums(self):
        video = Path(self.tmp.name) / "abc.mp4"
        video.write_bytes(b"video bytes")
        request = run_requests.prepare(self.s3, STORAGE, "youtube", "youtube-001", {"abc.mp4": video})
        record = {"status": "SUCCEEDED", "request": request}
        self.s3.put_object("cleaned", "runs/youtube-001/SUCCESS.json", json.dumps(record).encode())

        provenance = {"source": "YouTube", "git_commit": None}
        copied = run_requests.copy_run_sources(self.s3, STORAGE, "youtube-001", "datasets/youtube/v1", provenance,
                                               "youtube")
        self.assertEqual(self.s3.objects[("raw", "datasets/youtube/v1/abc.mp4")][-1], b"video bytes")
        self.assertEqual(copied["copied_from"]["run_id"], "youtube-001")
        self.assertEqual(copied["files"][0]["sha256"], hashlib.sha256(b"video bytes").hexdigest())
        again = run_requests.copy_run_sources(self.s3, STORAGE, "youtube-001", "datasets/youtube/v1", provenance,
                                              "youtube")
        self.assertEqual(again, copied)  # a rerun reuses the copies and the record
        self.s3.put_object("raw", "datasets/youtube/v2/abc.mp4", b"different")
        with self.assertRaisesRegex(ValueError, "differs"):
            run_requests.copy_run_sources(self.s3, STORAGE, "youtube-001", "datasets/youtube/v2", provenance, "youtube")
        with self.assertRaisesRegex(ValueError, "not a clinical run"):  # seeding UI-PRMD from a YouTube run
            run_requests.copy_run_sources(self.s3, STORAGE, "youtube-001", "datasets/ui_prmd/v9", provenance, "clinical")

    def test_youtube_provenance_lists_video_urls_and_untracked_media(self):
        manifest = Path(self.tmp.name) / "manifest.json"
        manifest.write_text(json.dumps({"sources": [{"video_id": "abc", "url": "https://www.youtube.com/watch?v=abc"}]}))
        with patch.object(workflow, "load_manifest", side_effect=lambda path: json.loads(Path(path).read_text())):
            record = workflow.seed_provenance("youtube", {"manifest.json": manifest})
        self.assertEqual(record["videos"], [{"video_id": "abc", "url": "https://www.youtube.com/watch?v=abc"}])
        self.assertEqual((record["git_commit"], record["copied_from"]), (None, "local files not tracked in git"))

    def test_objects_without_a_stored_checksum_are_hashed(self):
        self.s3.put_object("raw", "datasets/old/a.txt", b"old")
        entry = run_requests.pin_object(self.s3, "raw", "datasets/old/a.txt")
        self.assertEqual(entry["sha256"], hashlib.sha256(b"old").hexdigest())

    def test_create_once_refuses_different_content(self):
        run_requests.create_once(self.s3, "raw", "uploads/x/a.json", b"one")
        self.assertEqual(run_requests.create_once(self.s3, "raw", "uploads/x/a.json", b"one"), "1")
        with self.assertRaisesRegex(ValueError, "different content"):
            run_requests.create_once(self.s3, "raw", "uploads/x/a.json", b"two")


if __name__ == "__main__":
    unittest.main()
