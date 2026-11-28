"""The run chain with in-memory S3 and Step Functions; nothing reaches AWS."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError

from a2.infra.scripts import chain, workflow
from a2.infra.tests.test_workflow import MemoryS3


STORAGE = SimpleNamespace(raw_bucket="raw", cleaned_bucket="cleaned")


class S3(MemoryS3):
    def get_object(self, Bucket, Key, VersionId=None):
        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        return super().get_object(Bucket, Key, VersionId)

    def accept(self, run_id, dataset):
        record = {"status": "SUCCEEDED", "request": {"run_id": run_id, "dataset": dataset}}
        self.put_object("cleaned", f"runs/{run_id}/SUCCESS.json", json.dumps(record).encode())


class StepFunctions:
    """Executions finish on the first poll; a run listed in fail ends FAILED, others are accepted."""

    def __init__(self, s3, fail=(), running=(), expire_once=False):
        self.s3, self.fail, self.started = s3, set(fail), []
        self.running = [{"name": f"{run_id}-0000abcd", "executionArn": f"arn:{run_id}:{dataset}"}
                        for run_id, dataset in running]
        self.expire_once = expire_once

    def start_execution(self, stateMachineArn, name, input):
        request = json.loads(input)
        self.started.append(request["run_id"])
        return {"executionArn": f"arn:{request['run_id']}:{request['dataset']}"}

    def get_paginator(self, name):
        return SimpleNamespace(paginate=lambda **options: [{"executions": self.running}])

    def describe_execution(self, executionArn):
        if self.expire_once:
            self.expire_once = False
            raise ClientError({"Error": {"Code": "ExpiredTokenException"}}, "DescribeExecution")
        _, run_id, dataset = executionArn.split(":")
        if run_id in self.fail:
            return {"status": "FAILED", "error": "States.TaskFailed"}
        self.s3.accept(run_id, dataset)
        return {"status": "SUCCEEDED"}


class Logs:
    def __init__(self, events=()):
        self.events = list(events)

    def get_paginator(self, name):
        return SimpleNamespace(paginate=lambda logGroupName, startTime: [
            {"events": [event for event in self.events if event["timestamp"] >= startTime]}])


def request(run_id, dataset):
    return {"run_id": run_id, "dataset": dataset, "manifest_uri": f"s3://raw/uploads/{run_id}/request.json",
            "manifest_version": "1", "manifest_sha256": "0" * 64}


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.s3 = S3()
        self.prepared = []

        def fake(dataset):
            def prepare(s3, storage, *args, **kwargs):
                run_id = args[1] if dataset in ("silver", "kinecal") else args[0]
                self.prepared.append((run_id, args, kwargs))
                return request(run_id, args[0] if dataset in ("silver", "kinecal") else dataset)
            return prepare

        for name, dataset in (("prepare", "silver"), ("prepare_kinecal", "kinecal"),
                              ("prepare_gold", "gold"), ("prepare_training", "training")):
            patcher = patch.object(workflow, name, fake(dataset))
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(workflow, "prepare_clinical_inputs", return_value={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_chain(self, sfn, logs=None, **options):
        self.refreshes = 0

        def clients(refresh=False):
            self.refreshes += refresh
            return self.s3, sfn, logs or Logs()

        return chain.run_chain(clients, STORAGE, name="sts", recipe={"seed": 490},
                               settings=lambda dataset: {"state_machine_arn": f"sm:{dataset}", "log_group": "group"},
                               requests=Path(self.tmp.name), poll=0, sleep=lambda _: None, now=lambda: 0, **options)

    def test_credentials_that_stay_expired_stop_with_a_clear_error(self):
        sfn = StepFunctions(self.s3)
        sfn.describe_execution = lambda executionArn: (_ for _ in ()).throw(
            ClientError({"Error": {"Code": "ExpiredTokenException"}}, "DescribeExecution"))
        with self.assertRaisesRegex(RuntimeError, "aws login"):
            self.run_chain(sfn, sources=["kinecal"])

    def test_refresh_replaces_boto3s_cached_credentials(self):
        from a2.infra.scripts import s3_runtime

        fresh = {"AWS_ACCESS_KEY_ID": "new", "AWS_SECRET_ACCESS_KEY": "secret", "AWS_SESSION_TOKEN": "token",
                 "AWS_REGION": "us-east-2", "AWS_DEFAULT_REGION": "us-east-2"}
        with patch.dict("os.environ", {"AWS_ACCESS_KEY_ID": "old", "AWS_SECRET_ACCESS_KEY": "old"}), \
                patch.object(s3_runtime, "credential_settings", return_value=fresh), \
                patch.object(s3_runtime, "command_json", return_value={}):
            import boto3

            boto3.setup_default_session()
            self.assertEqual(boto3.DEFAULT_SESSION.get_credentials().access_key, "old")
            s3_runtime.refresh_credentials("us-east-2")
            self.assertEqual(boto3.DEFAULT_SESSION.get_credentials().access_key, "new")

    def test_worker_log_lines_are_printed_while_waiting(self):
        logs = Logs([{"timestamp": 5, "logStreamName": "process/worker/abc", "message": "Fetched 1000/2000 frames\n"}])
        with patch("builtins.print") as printed:
            self.run_chain(StepFunctions(self.s3), logs=logs, sources=["kinecal"])
        self.assertIn("  [process] Fetched 1000/2000 frames", [call.args[0] for call in printed.call_args_list])

    def test_rerun_waits_on_a_running_execution_instead_of_starting_another(self):
        sfn = StepFunctions(self.s3, running=[("sts-kinecal", "kinecal")])
        self.run_chain(sfn, sources=["kinecal"])
        self.assertEqual(sfn.started, ["gold-sts", "train-sts"])
        self.assertNotIn("sts-kinecal", [run_id for run_id, _, _ in self.prepared])

    def test_expired_credentials_are_renewed_while_waiting(self):
        sfn = StepFunctions(self.s3, expire_once=True)
        self.run_chain(sfn, sources=["kinecal"])
        self.assertEqual(sfn.started, ["sts-kinecal", "gold-sts", "train-sts"])
        self.assertGreater(self.refreshes, 6)  # each stage start and preparation, plus the expired poll

    def test_runs_silver_then_gold_then_training(self):
        sfn = StepFunctions(self.s3)
        result = self.run_chain(sfn, sources=["clinical", "kinecal"], silver_runs=["youtube-001"])
        self.assertEqual(sfn.started, ["sts-clinical", "sts-kinecal", "gold-sts", "train-sts"])
        self.assertEqual(result, {"silver": ["sts-clinical", "sts-kinecal", "youtube-001"],
                                  "gold": "gold-sts", "training": "train-sts"})
        gold = next(args for run_id, args, _ in self.prepared if run_id == "gold-sts")
        self.assertEqual(gold[1], ["sts-clinical", "sts-kinecal", "youtube-001"])
        training = next(args for run_id, args, _ in self.prepared if run_id == "train-sts")
        self.assertEqual(training[1], "gold-sts")

    def test_rerun_skips_accepted_runs_and_restarts_saved_requests(self):
        self.s3.accept("sts-kinecal", "kinecal")
        saved = Path(self.tmp.name) / "gold-sts.json"
        saved.write_text(json.dumps(request("gold-sts", "gold")), encoding="utf-8")
        sfn = StepFunctions(self.s3)
        self.run_chain(sfn, sources=["kinecal"])
        self.assertEqual(sfn.started, ["gold-sts", "train-sts"])
        self.assertEqual([run_id for run_id, _, _ in self.prepared], ["train-sts"])

    def test_a_failed_silver_run_stops_the_chain(self):
        sfn = StepFunctions(self.s3, fail={"sts-kinecal"})
        with self.assertRaisesRegex(RuntimeError, "sts-kinecal"):
            self.run_chain(sfn, sources=["clinical", "kinecal"])
        self.assertEqual(sfn.started, ["sts-clinical", "sts-kinecal"])
        # The failed run's request is saved, so rerunning restarts it without uploading again.
        self.assertTrue((Path(self.tmp.name) / "sts-kinecal.json").is_file())

    def test_names_and_sources_are_checked(self):
        sfn = StepFunctions(self.s3)
        with self.assertRaisesRegex(ValueError, "--name"):
            chain.run_chain(lambda refresh=False: (self.s3, sfn, Logs()), STORAGE, name="gold-x", sources=["kinecal"],
                            recipe={}, settings=dict)
        with self.assertRaisesRegex(ValueError, "Sources"):
            self.run_chain(sfn, sources=[])
        self.s3.accept("sts-kinecal", "clinical")
        with self.assertRaisesRegex(ValueError, "accepted clinical run"):
            self.run_chain(sfn, sources=["kinecal"])

    def test_cli_requires_a_split_choice(self):
        with self.assertRaises(SystemExit), patch("sys.stderr"):
            workflow.main(["run", "--name", "sts", "--sources", "kinecal"])


if __name__ == "__main__":
    unittest.main()
