"""Start a workflow run once and wait for its accepted SUCCESS.json, for the laptop run scripts.

exercise_run and rehab24_run both use this; the chain has its own wait (chain.wait), which
follows one chain execution and its logs instead of accepted runs.
"""

import time

from botocore.exceptions import ClientError

from infra.scripts.chain import EXPIRED, error_code, running_execution
from infra.scripts.s3_runtime import refresh_credentials
from infra.scripts.workflow import start
from infra.worker.run_requests import accepted_dataset
from infra.worker.workflow_worker import aws_client, get_json


class RenewingClients:
    """Refresh before polling and recover an expiry between refresh and an API call."""

    def __init__(self, region):
        self.region = region
        self.s3, self.sfn = aws_client("s3"), aws_client("stepfunctions")
        self.refreshed_at = time.monotonic()

    def renew(self):
        refresh_credentials(self.region)
        self.s3, self.sfn = aws_client("s3"), aws_client("stepfunctions")
        self.refreshed_at = time.monotonic()

    def call(self, operation):
        if time.monotonic() - self.refreshed_at >= 240:
            self.renew()
        for attempt in range(3):
            try:
                return operation(self.s3, self.sfn)
            except ClientError as error:
                if error_code(error) not in EXPIRED or attempt == 2:
                    raise
                self.renew()


def launch(clients, settings, run_id, request):
    """The running execution of run_id, or a new one."""
    return clients.call(lambda s3, sfn: running_execution(sfn, settings["state_machine_arn"], run_id)
                        or start(sfn, settings, request))


def wait_until_accepted(clients, storage, runs, *, on_accepted, on_status=None, poll=10, sleep=time.sleep,
                        log=lambda message: print(message, flush=True)):
    """Poll until every run has an accepted SUCCESS.json of its dataset.

    runs maps run_id to (dataset, execution ARN or None for a run already accepted).
    on_accepted(run_id, record) is called once per run; on_status(run_id, execution) on every poll
    of a run that is not accepted yet. Accepted runs are never described.
    Raises if an execution stops (or succeeds) without an accepted SUCCESS.json.
    """
    pending, rounds = dict(runs), 0
    while pending:
        for run_id, (dataset, arn) in list(pending.items()):
            # An accepted run is never described: its saved execution may have left Step Functions'
            # history, or be an earlier FAILED attempt, and neither should touch an accepted run.
            found = clients.call(lambda s3, sfn: accepted_dataset(s3, storage, run_id))
            execution = None
            if found is None and arn:
                execution = clients.call(lambda s3, sfn: sfn.describe_execution(executionArn=arn))
                # Check again after describing: a run accepted just after a SUCCEEDED describe is not
                # mistaken for one that succeeded without SUCCESS.json.
                found = clients.call(lambda s3, sfn: accepted_dataset(s3, storage, run_id))
                if found is None and on_status:
                    on_status(run_id, execution)
            if found == dataset:
                record = clients.call(lambda s3, sfn: get_json(s3, storage.cleaned_bucket, f"runs/{run_id}/SUCCESS.json")[0])
                on_accepted(run_id, record)
                del pending[run_id]
            elif found is not None:
                raise ValueError(f"{run_id} is an accepted {found} run, not {dataset}")
            elif execution is None:
                raise RuntimeError(f"{run_id} is not accepted and has no execution to wait for")
            elif execution["status"] == "SUCCEEDED":
                raise RuntimeError(f"{run_id} succeeded without an accepted SUCCESS.json")
            elif execution["status"] != "RUNNING":
                raise RuntimeError(f"{run_id}: {execution['status']} {execution.get('error')} {execution.get('cause')}")
        if pending:
            if rounds % 6 == 0:
                log("Waiting for " + ", ".join(pending))
            rounds += 1
            sleep(poll)
