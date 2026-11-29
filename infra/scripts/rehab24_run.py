"""Run REHAB24 silver then exercise gold, resuming a saved report safely."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from botocore.exceptions import ClientError

from data_pipeline.shared.config import PROJECT_ROOT
from infra.scripts.chain import EXPIRED, error_code, running_execution
from infra.scripts.s3_runtime import environment_storage, refresh_credentials
from infra.scripts.workflow import prepare_from_s3, start, workflow_settings
from infra.worker.run_requests import accepted_dataset, prepare_gold
from infra.worker.workflow_worker import RUN_ID, aws_client, get_json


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


def run_batch(storage, run_id, report_path, *, prefix="datasets/REHAB24/v1", clients=None,
              sleep=time.sleep, poll=30):
    clients = clients or RenewingClients(storage.region)
    report_path = Path(report_path)
    report = json.loads(report_path.read_text()) if report_path.exists() else {
        "run_id": run_id, "source_prefix": prefix, "executions": {}, "accepted": {},
        "raw_bucket": storage.raw_bucket, "cleaned_bucket": storage.cleaned_bucket}
    if (report.get("run_id") != run_id or report.get("source_prefix") != prefix
            or report.get("raw_bucket") != storage.raw_bucket or report.get("cleaned_bucket") != storage.cleaned_bucket):
        raise ValueError("Report belongs to another batch, source prefix or environment")

    def save():
        report["updated_at"] = datetime.now(timezone.utc).isoformat()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + "\n")

    try:
        for dataset, stage_id in (("rehab24", run_id), ("exercise_gold", f"exercise-gold-{run_id}")):
            report.update(phase=dataset, status="RUNNING")
            report.pop("failure", None)
            save()
            accepted = clients.call(lambda s3, sfn: accepted_dataset(s3, storage, stage_id))
            if accepted is not None and accepted != dataset:
                raise ValueError(f"{stage_id} belongs to another dataset")
            if accepted is None and stage_id not in report["executions"]:
                request_path = report_path.parent / f"{stage_id}.json"
                if request_path.exists():
                    request = json.loads(request_path.read_text())
                    if request.get("run_id") != stage_id or request.get("dataset") != dataset:
                        raise ValueError("Saved request belongs to another run")
                else:
                    request = clients.call(lambda s3, sfn: (
                        prepare_from_s3(s3, storage, dataset, stage_id, prefix) if dataset == "rehab24"
                        else prepare_gold(s3, storage, stage_id, [run_id], dataset="exercise_gold")))
                    request_path.write_text(json.dumps(request, indent=2) + "\n")
                settings = workflow_settings(dataset, storage.environment)
                arn = clients.call(lambda s3, sfn: running_execution(sfn, settings["state_machine_arn"], stage_id)
                                   or start(sfn, settings, request))
                report["executions"][stage_id] = arn
                save()
                print(json.dumps({"run_id": stage_id, "execution": arn}), flush=True)
            while accepted is None:
                execution = clients.call(lambda s3, sfn: sfn.describe_execution(executionArn=report["executions"][stage_id]))
                accepted = clients.call(lambda s3, sfn: accepted_dataset(s3, storage, stage_id))
                report["execution_status"] = execution["status"]
                save()
                if execution["status"] not in ("RUNNING", "SUCCEEDED"):
                    report.update(status=execution["status"], failure={k: execution.get(k) for k in ("error", "cause")})
                    save()
                    raise RuntimeError(f"{stage_id}: {execution['status']} {report['failure']}")
                if accepted is None:
                    if execution["status"] == "SUCCEEDED":
                        raise RuntimeError(f"{stage_id} succeeded without an accepted SUCCESS.json")
                    sleep(poll)
            if accepted != dataset:
                raise ValueError(f"{stage_id}: unexpected accepted dataset {accepted}")
            record = clients.call(lambda s3, sfn: get_json(s3, storage.cleaned_bucket, f"runs/{stage_id}/SUCCESS.json")[0])
            report["accepted"][stage_id] = record
            save()
            print(json.dumps({"run_id": stage_id, "summary": record["summary"],
                              "output": record["accepted_output_uri"]}), flush=True)
        report.update(status="SUCCEEDED", phase="complete")
        save()
        return report
    except Exception as error:
        if report["status"] == "RUNNING":
            report.update(status="MONITOR_ERROR", failure={"type": type(error).__name__, "message": str(error)})
            save()
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--environment", choices=("dev", "prod"), default="dev")
    parser.add_argument("--source-prefix", default="datasets/REHAB24/v1")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    if not RUN_ID.fullmatch(f"exercise-gold-{args.run_id}"):
        parser.error("run-id and its exercise-gold- prefixed ID must fit 64 characters")
    path = args.report or PROJECT_ROOT / "infra/.requests" / f"{args.run_id}-status.json"
    with environment_storage(args.environment) as storage:
        run_batch(storage, args.run_id, path, prefix=args.source_prefix)


if __name__ == "__main__":
    main()
