"""wait_until_accepted: accepted runs are never described; unaccepted ones are described, then checked again."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from infra.scripts import run_monitor as monitor

STORAGE = SimpleNamespace(cleaned_bucket="clean")
RECORD = ({"summary": {}}, b"")


def clients_for(sfn):
    return SimpleNamespace(call=lambda operation: operation(Mock(), sfn))


class WaitTests(unittest.TestCase):
    def wait(self, sfn, accepted, runs, on_status=None):
        seen = []
        with patch.object(monitor, "accepted_dataset", side_effect=lambda s3, storage, run_id: accepted(run_id)), \
             patch.object(monitor, "get_json", return_value=RECORD):
            monitor.wait_until_accepted(clients_for(sfn), STORAGE, runs, on_accepted=lambda r, _: seen.append(r),
                                        on_status=on_status, sleep=lambda _: None, log=lambda _: None)
        return seen

    def test_an_accepted_run_is_not_described_even_with_a_saved_execution(self):
        # A rerun: the saved execution has aged out of the history (or failed before a later retry).
        sfn = Mock()
        sfn.describe_execution.side_effect = AssertionError("an accepted run must not be described")
        on_status = Mock()
        seen = self.wait(sfn, lambda run_id: "rehab24", {"rehab24-x": ("rehab24", "arn:old")}, on_status)
        self.assertEqual(seen, ["rehab24-x"])
        sfn.describe_execution.assert_not_called()
        on_status.assert_not_called()

    def test_a_run_accepted_right_after_a_succeeded_describe_is_not_an_error(self):
        state = {"accepted": False}
        sfn = Mock()
        def describe(**_):
            state["accepted"] = True  # SUCCESS.json lands between the describe and the second check
            return {"status": "SUCCEEDED"}
        sfn.describe_execution.side_effect = describe
        on_status = Mock()
        seen = self.wait(sfn, lambda run_id: "rehab24" if state["accepted"] else None,
                         {"rehab24-x": ("rehab24", "arn:new")}, on_status)
        self.assertEqual(seen, ["rehab24-x"])
        on_status.assert_not_called()

    def test_a_failed_unaccepted_run_reports_its_status_and_raises(self):
        sfn = Mock()
        sfn.describe_execution.return_value = {"status": "FAILED", "error": "States.TaskFailed", "cause": "boom"}
        on_status = Mock()
        with self.assertRaisesRegex(RuntimeError, "FAILED States.TaskFailed boom"):
            self.wait(sfn, lambda run_id: None, {"rehab24-x": ("rehab24", "arn:new")}, on_status)
        on_status.assert_called_once()

    def test_a_succeeded_run_without_success_json_raises(self):
        sfn = Mock()
        sfn.describe_execution.return_value = {"status": "SUCCEEDED"}
        with self.assertRaisesRegex(RuntimeError, "without an accepted SUCCESS.json"):
            self.wait(sfn, lambda run_id: None, {"rehab24-x": ("rehab24", "arn:new")})


if __name__ == "__main__":
    unittest.main()
