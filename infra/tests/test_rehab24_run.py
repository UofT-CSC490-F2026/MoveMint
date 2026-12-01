"""Credential recovery and sequencing of the REHAB24 batch monitor."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError

from infra.scripts import rehab24_run as runner, run_monitor as monitor


class MonitorTests(unittest.TestCase):
    def test_expired_call_renews_clients_and_retries_same_operation(self):
        for code in ("ExpiredToken", "ExpiredTokenException", "RequestExpired"):
            with self.subTest(code=code), patch.object(monitor, "aws_client", side_effect=["s3-old", "sfn-old", "s3-new", "sfn-new"]), \
                 patch.object(monitor, "refresh_credentials") as refresh:
                clients = runner.RenewingClients("us-east-2")
                operation = Mock(side_effect=[ClientError({"Error": {"Code": code}}, "GetObject"), "accepted"])
                self.assertEqual(clients.call(operation), "accepted")
                self.assertEqual(operation.call_args_list[0].args, ("s3-old", "sfn-old"))
                self.assertEqual(operation.call_args_list[1].args, ("s3-new", "sfn-new"))
                refresh.assert_called_once_with("us-east-2")

    def test_refreshes_before_operation_and_does_not_retry_other_errors(self):
        with patch.object(monitor, "aws_client"), patch.object(monitor, "refresh_credentials") as refresh, \
             patch.object(monitor.time, "monotonic", side_effect=[0, 241, 241]):
            clients = runner.RenewingClients("us-east-2")
            error = ClientError({"Error": {"Code": "AccessDenied"}}, "GetObject")
            operation = Mock(side_effect=error)
            with self.assertRaises(ClientError):
                clients.call(operation)
            self.assertEqual(operation.call_count, 1)
            refresh.assert_called_once()

    def test_monitor_waits_for_accepted_silver_before_starting_gold_and_resumes(self):
        storage = SimpleNamespace(raw_bucket="raw", cleaned_bucket="clean", region="us-east-2", environment="dev")
        accepted, started = set(), []
        sfn = Mock()
        def describe(**options):
            accepted.add(options["executionArn"])
            return {"status": "SUCCEEDED"}
        sfn.describe_execution.side_effect = describe
        clients = SimpleNamespace(call=lambda operation: operation(Mock(), sfn))
        def dataset(s3, storage, run_id):
            return ("exercise_gold" if run_id.startswith("exercise-gold-") else "rehab24") if run_id in accepted else None
        def prepare_gold(*args, **kwargs):
            self.assertIn("rehab24-test", accepted)
            return {"run_id": args[2], "dataset": "exercise_gold"}
        def start(sfn, settings, request):
            started.append(request["run_id"])
            return request["run_id"]
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(runner, "accepted_dataset", side_effect=dataset), \
             patch.object(monitor, "accepted_dataset", side_effect=dataset), \
             patch.object(runner, "prepare_from_s3", return_value={"run_id": "rehab24-test", "dataset": "rehab24"}), \
             patch.object(runner, "prepare_gold", side_effect=prepare_gold), \
             patch.object(runner, "workflow_settings", return_value={"state_machine_arn": "machine"}), \
             patch.object(monitor, "running_execution", return_value=None), \
             patch.object(monitor, "start", side_effect=start), \
             patch.object(monitor, "get_json", return_value=({"summary": {}, "accepted_output_uri": "output"}, b"")):
            report = Path(directory) / "status.json"
            result = runner.run_batch(storage, "rehab24-test", report, clients=clients)
            self.assertEqual(result["status"], "SUCCEEDED")
            self.assertEqual(started, ["rehab24-test", "exercise-gold-rehab24-test"])
            runner.run_batch(storage, "rehab24-test", report, clients=clients)
            self.assertEqual(len(started), 2)


if __name__ == "__main__":
    unittest.main()
