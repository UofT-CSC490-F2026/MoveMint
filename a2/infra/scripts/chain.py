"""Run silver → gold → training as one chain. Accepted runs are skipped, so rerunning resumes."""

import json
import time

from botocore.exceptions import ClientError

from a2.infra.worker.workflow_worker import KINECAL_GROUPS, RUN_ID, RUN_PREFIXES, SILVER_DATASETS
from a2.pipelines.shared.config import PROJECT_ROOT


REQUESTS = PROJECT_ROOT / "a2/infra/.requests"


def accepted_dataset(s3, storage, run_id):
    """Dataset of an accepted run, or None if the run has no SUCCESS.json."""
    from .workflow import success_reference

    try:
        return success_reference(s3, storage.cleaned_bucket, run_id)[1]
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            return None
        raise


def run_stage(s3, sfn, storage, stage, *, settings, requests=REQUESTS, poll=5, sleep=time.sleep):
    """Start each {run_id: (dataset, prepare)} not yet accepted, wait for all, fail on any failure.

    A saved request is restarted as is: a fresh execution of a pinned request is a retry.
    """
    from .workflow import start, status

    executions = {}
    for run_id, (dataset, prepare) in stage.items():
        found = accepted_dataset(s3, storage, run_id)
        if found == dataset:
            print(f"{run_id}: already accepted", flush=True)
            continue
        if found is not None:
            raise ValueError(f"{run_id} is an accepted {found} run, not {dataset}")
        path = requests / f"{run_id}.json"
        if path.is_file():
            request = json.loads(path.read_text(encoding="utf-8"))
        else:
            request = prepare()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(request, indent=2) + "\n", encoding="utf-8")
        if request.get("run_id") != run_id or request.get("dataset") != dataset:
            raise ValueError(f"{path} is not a {dataset} request for {run_id}")
        executions[run_id] = start(sfn, settings(dataset), request)
        print(f"{run_id}: started {executions[run_id]}", flush=True)
    results = {run_id: status(sfn, arn) for run_id, arn in executions.items()}
    while any(result["status"] == "RUNNING" for result in results.values()):
        sleep(poll)
        results = {run_id: status(sfn, executions[run_id]) if result["status"] == "RUNNING" else result
                   for run_id, result in results.items()}
    failed = {run_id: result for run_id, result in results.items() if result["status"] != "SUCCEEDED"}
    if failed:
        raise RuntimeError("Failed: " + ", ".join(f"{run_id} ({result['status']})" for run_id, result in failed.items()))


def check_name(name):
    if not RUN_ID.fullmatch(f"train-{name}-kinecal_fallers") or name.startswith(tuple(RUN_PREFIXES.values())):
        raise ValueError("--name must be a short run ID that does not start with gold-, frontend- or train-")


def run_chain(s3, sfn, storage, *, name, sources, silver_runs=(), previous_gold=None, recipe,
              exercise_id="sit_to_stand", settings, **options):
    """Build silver for each source, then gold over those plus silver_runs, then train on it."""
    from . import workflow

    check_name(name)
    unknown = set(sources) - set(SILVER_DATASETS)
    if unknown or (not sources and not silver_runs):
        raise ValueError(f"Sources must be silver datasets {SILVER_DATASETS}, or give --silver-runs")

    def silver(dataset, run_id):
        if dataset in KINECAL_GROUPS:
            return lambda: workflow.prepare_kinecal(s3, storage, dataset, run_id)
        inputs = {"clinical": workflow.prepare_clinical_inputs, "youtube": workflow.prepare_youtube_inputs}[dataset]
        return lambda: workflow.prepare(s3, storage, dataset, run_id, inputs())

    built = {f"{name}-{dataset}": (dataset, silver(dataset, f"{name}-{dataset}")) for dataset in sources}
    run_stage(s3, sfn, storage, built, settings=settings, **options)
    gold_run = f"gold-{name}"
    run_stage(s3, sfn, storage, {gold_run: ("gold", lambda: workflow.prepare_gold(
        s3, storage, gold_run, [*built, *silver_runs], previous_gold))}, settings=settings, **options)
    training_run = f"train-{name}"
    run_stage(s3, sfn, storage, {training_run: ("training", lambda: workflow.prepare_training(
        s3, storage, training_run, gold_run, recipe, exercise_id=exercise_id))}, settings=settings, **options)
    return {"silver": [*built, *silver_runs], "gold": gold_run, "training": training_run}
