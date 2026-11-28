"""Run silver → gold → training as one chain. Accepted runs are skipped, so rerunning resumes."""

import json
import time

from botocore.exceptions import ClientError, ConnectionClosedError, EndpointConnectionError

from a2.infra.worker.workflow_worker import KINECAL_GROUPS, RUN_ID, RUN_PREFIXES, SILVER_DATASETS
from a2.pipelines.shared.config import PROJECT_ROOT


REQUESTS = PROJECT_ROOT / "a2/infra/.requests"
EXPIRED = ("ExpiredToken", "ExpiredTokenException", "RequestExpired")


def error_code(error):
    return error.response.get("Error", {}).get("Code")


def accepted_dataset(s3, storage, run_id):
    """Dataset of an accepted run, or None if the run has no SUCCESS.json."""
    from .workflow import success_reference

    try:
        return success_reference(s3, storage.cleaned_bucket, run_id)[1]
    except ClientError as error:
        if error_code(error) in ("NoSuchKey", "404"):
            return None
        raise


def running_execution(sfn, state_machine_arn, run_id):
    """ARN of a running execution of run_id (named <run_id>-<8 hex>), or None."""
    pages = sfn.get_paginator("list_executions").paginate(stateMachineArn=state_machine_arn, statusFilter="RUNNING")
    for page in pages:
        for execution in page["executions"]:
            if execution["name"].rsplit("-", 1)[0] == run_id:
                return execution["executionArn"]
    return None


def print_new_logs(logs, group, since_ms):
    """Print worker log lines newer than since_ms; return the newest timestamp seen. Best effort."""
    try:
        for page in logs.get_paginator("filter_log_events").paginate(logGroupName=group, startTime=since_ms + 1):
            for event in page["events"]:
                stage = event["logStreamName"].split("/", 1)[0]
                print(f"  [{stage}] {event['message'].strip()}", flush=True)
                since_ms = max(since_ms, event["timestamp"])
    except (ClientError, EndpointConnectionError, ConnectionClosedError):
        pass
    return since_ms


def launch(clients, storage, stage, settings, requests):
    """Start each {run_id: (dataset, prepare(s3))} not yet accepted; return {run_id: execution ARN}.

    A running execution is attached to; a saved request is restarted as is (a retry).
    """
    from .workflow import start

    s3, sfn, _ = clients(True)
    executions = {}
    for run_id, (dataset, prepare) in stage.items():
        found = accepted_dataset(s3, storage, run_id)
        if found == dataset:
            print(f"{run_id}: already accepted", flush=True)
            continue
        if found is not None:
            raise ValueError(f"{run_id} is an accepted {found} run, not {dataset}")
        machine = settings(dataset)
        running = machine.get("state_machine_arn") and running_execution(sfn, machine["state_machine_arn"], run_id)
        if running:
            executions[run_id] = running
            print(f"{run_id}: waiting on running {running}", flush=True)
            continue
        path = requests / f"{run_id}.json"
        if path.is_file():
            request = json.loads(path.read_text(encoding="utf-8"))
        else:
            request = prepare(s3)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(request, indent=2) + "\n", encoding="utf-8")
        if request.get("run_id") != run_id or request.get("dataset") != dataset:
            raise ValueError(f"{path} is not a {dataset} request for {run_id}")
        s3, sfn, _ = clients(True)  # preparation can outlast the credentials
        executions[run_id] = start(sfn, machine, request)
        print(f"{run_id}: started {executions[run_id]}", flush=True)
    return executions


def wait(clients, executions, log_groups, *, poll, sleep, log_every, now):
    """Poll until no execution is running, printing worker logs; return {run_id: final status}.

    Expired credentials are renewed (up to 3 times in a row); network drops are waited out.
    """
    from .workflow import status

    _, sfn, logs = clients(False)
    results, expired, since_ms, logged_at = {}, 0, int(now() * 1000), 0.0
    while True:
        try:
            results = {run_id: status(sfn, arn) if results.get(run_id, {}).get("status", "RUNNING") == "RUNNING"
                       else results[run_id] for run_id, arn in executions.items()}
            expired = 0
        except ClientError as error:
            if error_code(error) not in EXPIRED:
                raise
            expired += 1
            if expired > 3:
                raise RuntimeError("AWS credentials stay expired after refreshing; run `aws login`, "
                                   "then rerun this command to resume") from error
            _, sfn, logs = clients(True)
            continue
        except (EndpointConnectionError, ConnectionClosedError):
            sleep(poll * 6)  # laptop offline or asleep; the executions keep running in AWS
            continue
        running = any(result["status"] == "RUNNING" for result in results.values())
        if now() - logged_at >= log_every or not running:
            for group in sorted(log_groups):
                since_ms = print_new_logs(logs, group, since_ms)
            logged_at = now()
        if not running:
            return results
        sleep(poll)


def run_stage(clients, storage, stage, *, settings, requests=REQUESTS, poll=5, sleep=time.sleep,
              log_every=30, now=time.time):
    """Launch a stage and wait for it; fail if any of its executions does not succeed.

    clients(refresh) returns (s3, stepfunctions, logs); refresh=True first renews credentials.
    """
    executions = launch(clients, storage, stage, settings, requests)
    log_groups = {settings(dataset).get("log_group") for dataset, _ in stage.values()} - {None}
    results = wait(clients, executions, log_groups, poll=poll, sleep=sleep, log_every=log_every, now=now)
    failed = {run_id: result for run_id, result in results.items() if result["status"] != "SUCCEEDED"}
    if failed:
        raise RuntimeError("Failed: " + ", ".join(f"{run_id} ({result['status']})" for run_id, result in failed.items()))


def check_name(name):
    if not RUN_ID.fullmatch(f"train-{name}-kinecal_fallers") or name.startswith(tuple(RUN_PREFIXES.values())):
        raise ValueError("--name must be a short run ID that does not start with gold-, frontend- or train-")


def run_chain(clients, storage, *, name, sources, silver_runs=(), previous_gold=None, recipe,
              exercise_id="sit_to_stand", baseline_run=None, gate_tolerance=None, settings, **options):
    """Build silver for each source, then gold over those plus silver_runs, then train on it."""
    from . import workflow

    check_name(name)
    unknown = set(sources) - set(SILVER_DATASETS)
    if unknown or (not sources and not silver_runs):
        raise ValueError(f"Sources must be silver datasets {SILVER_DATASETS}, or give --silver-runs")

    def silver(dataset, run_id):
        if dataset in KINECAL_GROUPS:
            return lambda s3: workflow.prepare_kinecal(s3, storage, dataset, run_id)
        inputs = {"clinical": workflow.prepare_clinical_inputs, "youtube": workflow.prepare_youtube_inputs}[dataset]
        return lambda s3: workflow.prepare(s3, storage, dataset, run_id, inputs())

    built = {f"{name}-{dataset}": (dataset, silver(dataset, f"{name}-{dataset}")) for dataset in sources}
    run_stage(clients, storage, built, settings=settings, **options)
    gold_run = f"gold-{name}"
    run_stage(clients, storage, {gold_run: ("gold", lambda s3: workflow.prepare_gold(
        s3, storage, gold_run, [*built, *silver_runs], previous_gold))}, settings=settings, **options)
    training_run = f"train-{name}"
    run_stage(clients, storage, {training_run: ("training", lambda s3: workflow.prepare_training(
        s3, storage, training_run, gold_run, recipe, baseline_run_id=baseline_run, exercise_id=exercise_id,
        gate_tolerance=gate_tolerance))}, settings=settings, **options)
    return {"silver": [*built, *silver_runs], "gold": gold_run, "training": training_run}
