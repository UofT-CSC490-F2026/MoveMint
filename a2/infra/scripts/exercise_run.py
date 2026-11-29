"""Run accepted bronze exercise batches through cloud silver and measurement gold only.

This deliberately does not invoke the training chain. A saved report names every
execution and accepted output; reruns reuse accepted runs and running executions.
"""

import argparse
import json
from pathlib import Path
import time

from a2.infra.scripts.s3_runtime import environment_storage, refresh_credentials
from a2.infra.scripts.workflow import prepare_from_s3, start, workflow_settings
from a2.infra.worker.run_requests import accepted_dataset, prepare_gold
from a2.infra.worker.workflow_worker import aws_client, get_json
from a2.pipelines.shared.config import PROJECT_ROOT
from a2.pipelines.shared.exercise_sources import EXERCISE_SOURCES


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--exercise", nargs="+", choices=tuple(EXERCISE_SOURCES), default=list(EXERCISE_SOURCES),
                        help="Exercises to run (default: all); gold then covers only these")
    parser.add_argument("--environment", choices=("dev", "prod"), default="dev")
    parser.add_argument("--report", type=Path, default=PROJECT_ROOT / "a2/infra/.requests/exercise-runs.json")
    args = parser.parse_args(argv)
    report = json.loads(args.report.read_text()) if args.report.exists() else {"batch": args.batch, "executions": {}, "accepted": {}}
    if report["batch"] != args.batch:
        raise ValueError("Report belongs to a different batch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    def save():
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with environment_storage(args.environment) as storage:
        s3, sfn = aws_client("s3"), aws_client("stepfunctions")
        def launch(dataset, run_id, request):
            machine = workflow_settings(dataset, args.environment)["state_machine_arn"]
            for page in sfn.get_paginator("list_executions").paginate(stateMachineArn=machine, statusFilter="RUNNING"):
                for execution in page["executions"]:
                    if execution["name"].startswith(run_id + "-"):
                        return execution["executionArn"]
            return start(sfn, workflow_settings(dataset, args.environment), request)
        runs = {}
        for exercise in args.exercise:
            run_id = f"{args.batch}-{exercise}"
            runs[run_id] = exercise
            if accepted_dataset(s3, storage, run_id) == exercise:
                continue
            request = prepare_from_s3(s3, storage, exercise, run_id, f"datasets/{exercise}/{args.batch}")
            report["executions"][run_id] = launch(exercise, run_id, request)
            save()
        def wait_for(selected):
            nonlocal s3, sfn
            checked = 0
            while True:
                if checked % 60 == 0:
                    refresh_credentials(storage.region)
                    s3, sfn = aws_client("s3"), aws_client("stepfunctions")
                pending = []
                for run_id, dataset in selected.items():
                    if run_id in report["accepted"]:
                        continue
                    found = accepted_dataset(s3, storage, run_id)
                    if found == dataset:
                        record, _ = get_json(s3, storage.cleaned_bucket, f"runs/{run_id}/SUCCESS.json")
                        report["accepted"][run_id] = record
                        print(json.dumps({"run_id": run_id, "summary": record["summary"]}), flush=True)
                        save()
                    else:
                        execution = sfn.describe_execution(executionArn=report["executions"][run_id])
                        if execution["status"] not in ("RUNNING", "SUCCEEDED"):
                            raise RuntimeError(f"{run_id}: {execution['status']} {execution.get('error')} {execution.get('cause')}")
                        pending.append(run_id)
                if not pending:
                    break
                if checked % 6 == 0:
                    print("Waiting for " + ", ".join(pending), flush=True)
                checked += 1
                time.sleep(10)
        wait_for(runs)
        selected = sorted(set(args.exercise))
        gold_id = (f"exercise-gold-{args.batch}" if selected == sorted(EXERCISE_SOURCES)
                   else f"exercise-gold-{args.batch}-" + "-".join(selected))
        if accepted_dataset(s3, storage, gold_id) != "exercise_gold":
            request = prepare_gold(s3, storage, gold_id, list(runs), dataset="exercise_gold")
            report["executions"][gold_id] = launch("exercise_gold", gold_id, request)
            save()
        wait_for({gold_id: "exercise_gold"})
        report["raw_bucket"], report["cleaned_bucket"] = storage.raw_bucket, storage.cleaned_bucket
        save()


if __name__ == "__main__":
    main()
