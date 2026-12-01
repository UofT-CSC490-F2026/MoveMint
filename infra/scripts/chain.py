"""Start the cloud chain: silver → gold → training run in AWS, so the laptop can disconnect.

The laptop prepares the silver requests (uploads or PhysioNet listing) and one pinned chain
request; the movemint-<env>-chain state machine runs everything else. Rerunning with the same
name resumes: accepted runs are skipped and a running chain is attached to.
"""

import hashlib
import json
import subprocess
import time
from uuid import uuid4

from botocore.exceptions import ClientError, ConnectionError as NetworkError, HTTPClientError

from infra.worker.chain_worker import chain_key
from infra.worker.exercise_routes import ROUTES, route
from infra.worker.run_requests import (
    GOLD_DEFAULTS, accepted_dataset, accepted_inputs, create_once, prepare_training_inputs, upload_file,
)
from infra.worker.workflow_worker import KINECAL_GROUPS, RUN_ID, RUN_PREFIXES, SILVER_DATASETS, json_bytes
from data_pipeline.shared.config import PROJECT_ROOT
from data_pipeline.synthetic import TRAIN_POOL_DEFAULTS


REQUESTS = PROJECT_ROOT / "infra/.requests"
NETWORK_ERRORS = (NetworkError, HTTPClientError)  # refused, dropped, timed out, SSL and proxy failures
EXPIRED = ("ExpiredToken", "ExpiredTokenException", "RequestExpired")


def error_code(error):
    return error.response.get("Error", {}).get("Code")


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
    except (ClientError, *NETWORK_ERRORS):
        pass
    return since_ms


def wait(clients, executions, log_groups, *, poll=5, sleep=time.sleep, log_every=30, now=time.time):
    """Poll until no execution is running, printing worker logs; return {name: final status}.

    Expired credentials are renewed (up to 3 times in a row); network drops are waited out.
    """
    from .workflow import status

    _, sfn, logs = clients(False)
    results, expired, since_ms, logged_at = {}, 0, int(now() * 1000), 0.0
    while True:
        try:
            results = {name: status(sfn, arn) if results.get(name, {}).get("status", "RUNNING") == "RUNNING"
                       else results[name] for name, arn in executions.items()}
            expired = 0
        except ClientError as error:
            if error_code(error) not in EXPIRED:
                raise
            expired += 1
            if expired > 3:
                raise RuntimeError("AWS credentials stay expired after refreshing. The chain keeps running in AWS; "
                                   "run `aws login`, then rerun this command to watch it again") from error
            try:
                _, sfn, logs = clients(True)
            except subprocess.CalledProcessError:  # the AWS CLI itself failed: login ended or network down
                sleep(poll * 6)
            continue
        except NETWORK_ERRORS:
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


def check_name(name):
    if not RUN_ID.fullmatch(f"train-{name}-kinecal_fallers") or name.startswith((*RUN_PREFIXES.values(), "chain-")):
        raise ValueError("--name must be a short run ID that does not start with gold-, frontend-, train- or chain-")


def silver_requests(s3, storage, name, sources, requests, s3_sources=None):
    """Requests for each source's silver run that is not accepted yet; saved requests are reused.

    s3_sources maps a dataset to a batch already under raw/datasets/, pinned without re-uploading.
    """
    from . import workflow

    s3_sources = s3_sources or {}

    pending = []
    for dataset in sources:
        run_id = f"{name}-{dataset}"
        found = accepted_dataset(s3, storage, run_id)
        if found == dataset:
            wanted = f"s3://{storage.raw_bucket}/{s3_sources[dataset].rstrip('/')}" if dataset in s3_sources else None
            if wanted and accepted_inputs(s3, storage, run_id).get("raw_uri") != wanted:
                raise ValueError(f"{run_id} is accepted but was not built from {wanted}; use a new --name")
            print(f"{run_id}: already accepted", flush=True)
            continue
        if found is not None:
            raise ValueError(f"{run_id} is an accepted {found} run, not {dataset}")
        path = requests / storage.raw_bucket / f"{run_id}.json"  # one folder per environment
        request = None
        for saved in (path, requests / f"{run_id}.json"):  # then the flat layout used before
            if saved.is_file():
                found = json.loads(saved.read_text(encoding="utf-8"))
                if found.get("manifest_uri", "").startswith(f"s3://{storage.raw_bucket}/"):
                    request = found  # another environment's request is prepared again here
                    break
        if request is None:
            if dataset in s3_sources:
                request = workflow.prepare_from_s3(s3, storage, dataset, run_id, s3_sources[dataset])
            elif dataset in KINECAL_GROUPS:
                request = workflow.prepare_kinecal(s3, storage, dataset, run_id)
            else:
                inputs = {"clinical": workflow.prepare_clinical_inputs, "youtube": workflow.prepare_youtube_inputs}
                request = workflow.prepare(s3, storage, dataset, run_id, inputs[dataset]())
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(request, indent=2) + "\n", encoding="utf-8")
        if request.get("run_id") != run_id or request.get("dataset") != dataset:
            raise ValueError(f"{path} is not a {dataset} request for {run_id}")
        pending.append(request)
    return pending


def publish_chain(s3, storage, chain_id, gold, training, youtube_manifest=None):
    """Upload the chain request (and the YouTube manifest gold and training pin) once; return its pinned reference."""
    manifest_key = chain_key(chain_id, "sources/youtube_manifest.json")
    entry = upload_file(s3, storage.raw_bucket, manifest_key, prepare_training_inputs(youtube_manifest)["youtube_manifest.json"])
    pinned = {"uri": f"s3://{storage.raw_bucket}/{manifest_key}", **entry}
    chain = {"schema_version": 1, "chain_id": chain_id, "gold": {**gold, "youtube_manifest": pinned},
             "training": {**training, "youtube_manifest": pinned}}
    content = json_bytes(chain)
    version = create_once(s3, storage.raw_bucket, chain_key(chain_id), content, ContentType="application/json")
    return {"chain_id": chain_id, "manifest_uri": f"s3://{storage.raw_bucket}/{chain_key(chain_id)}",
            "manifest_version": version, "manifest_sha256": hashlib.sha256(content).hexdigest()}


def run_chain(clients, storage, *, name, sources, s3_sources=None, silver_runs=(), previous_gold=None, recipe,
              exercise_id="sit_to_stand", baseline_run=None, gate_tolerance=None, settings,
              requests=REQUESTS, block=True, **wait_options):
    """Prepare silver, publish the chain request and start (or attach to) the cloud chain."""
    from infra.worker.training_worker import DEFAULT_GATE_TOLERANCE

    check_name(name)
    if not route(exercise_id).chain:
        # The chain builds sit-to-stand gold (gold-<name>), and its AWS role may only start that gold
        # workflow, so another exercise would fail at training after a wasted gold run.
        raise ValueError(f"The chain trains {', '.join(n for n, r in ROUTES.items() if r.chain)} only. "
                         f"For {exercise_id}, run "
                         f"python -m infra.scripts.exercise_run --batch <batch> --exercise {exercise_id} "
                         "--train train-<name> [--baseline <run>] [--extra-silver-runs ... --gold-run-id ...]")
    unknown = set(sources) - set(SILVER_DATASETS)
    if unknown or (not sources and not silver_runs):
        raise ValueError(f"Sources must be silver datasets {SILVER_DATASETS}, or give --silver-runs")
    s3, sfn, _ = clients(True)
    pending = silver_requests(s3, storage, name, sources, requests, s3_sources)
    chain_id, runs = f"chain-{name}", [*(f"{name}-{dataset}" for dataset in sources), *silver_runs]
    # Gold makes the synthetic faults a recipe fits, once per gold run.
    synthetic = None if recipe.get("synthetic_weight") is None else TRAIN_POOL_DEFAULTS
    gold = {"run_id": f"gold-{name}", "silver_runs": runs, "previous_gold": previous_gold,
            "split_seed": GOLD_DEFAULTS.split_seed, "n_test": GOLD_DEFAULTS.n_test_participants,
            "synthetic": synthetic}
    training = {"run_id": f"train-{name}", "recipe": recipe, "exercise_id": exercise_id, "baseline_run": baseline_run,
                "gate_tolerance": DEFAULT_GATE_TOLERANCE if gate_tolerance is None else gate_tolerance}
    reference = publish_chain(s3, storage, chain_id, gold, training)
    s3, sfn, _ = clients(True)  # preparation can outlast the credentials
    machine = settings("chain").get("state_machine_arn")
    if not machine:
        raise ValueError("Deploy the chain workflow and its pinned image first")
    execution = running_execution(sfn, machine, chain_id)
    if execution:
        print(f"{chain_id}: attaching to running {execution}", flush=True)
    else:
        execution = sfn.start_execution(stateMachineArn=machine, name=f"{chain_id}-{uuid4().hex[:8]}",
                                        input=json.dumps({**reference, "silver": pending}))["executionArn"]
        print(f"{chain_id}: started {execution}", flush=True)
    result = {"execution_arn": execution, "silver": runs, "gold": gold["run_id"], "training": training["run_id"]}
    if block:
        groups = {settings(dataset).get("log_group") for dataset in (*sources, "gold", "training", "chain")} - {None}
        final = wait(clients, {chain_id: execution}, groups, **wait_options)[chain_id]
        if final["status"] != "SUCCEEDED":
            raise RuntimeError(f"{chain_id} {final['status']}: {final.get('error')} {final.get('cause')}")
    return result
