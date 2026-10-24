"""Upload samples, run clinical/YouTube pipelines locally against dev S3, and verify."""

import argparse
import json
import logging
from pathlib import Path
import subprocess
import tempfile
from functools import partial

from a2.pipelines.clinical import run_pipeline as run_clinical_pipeline
from a2.pipelines.shared.config import PROJECT_ROOT, PipelineConfig
from a2.pipelines.youtube import load_manifest
from a2.pipelines.youtube_pose import (
    DEFAULT_MANIFEST, DEFAULT_MODEL, run_pipeline as run_youtube_pipeline, validate_local_inputs,
)

from .s3_runtime import command_json, development_storage, upload_files
from .verify_pipeline_s3 import local_source_files, verify_clinical, verify_youtube


CLINICAL_DIRECTORY = PROJECT_ROOT / "a2/data/sample-raw-data/UI-PRMD/Segmented"
YOUTUBE_DIRECTORY = PROJECT_ROOT / "a2/data/sample-raw-data/youtube"


def prepare_clinical_inputs(source=None):
    return local_source_files(source if source is not None else CLINICAL_DIRECTORY)


def clinical_task_request(settings, raw_uri, cleaned_uri):
    """Use Terraform's pinned release and explicit inputs, never caller credentials."""
    if not settings.get("task_definition_arn"):
        raise ValueError("No clinical task definition: publish and apply an immutable container_image first")
    return {
        "cluster": settings["cluster_arn"], "taskDefinition": settings["task_definition_arn"],
        "launchType": "FARGATE", "platformVersion": "1.4.0", "count": 1,
        "networkConfiguration": {"awsvpcConfiguration": {
            "subnets": settings["subnet_ids"], "securityGroups": [settings["security_group_id"]],
            "assignPublicIp": settings["assign_public_ip"],
        }},
        "overrides": {"containerOverrides": [{"name": "clinical", "command": [
            raw_uri, "--output", cleaned_uri, "--env-only", "--segmented", "--source-unit", "cm",
            "--sample-rate-hz", "30",
        ]}]},
    }


def execute_clinical_fargate(settings, request):
    with tempfile.TemporaryDirectory(prefix="movemint-task-") as directory:
        path = Path(directory) / "request.json"
        path.write_text(json.dumps(request), encoding="utf-8")
        launched = command_json("aws", "ecs", "run-task", "--cli-input-json", "file://" + str(path),
                                "--region", settings["region"], "--output", "json", "--no-cli-pager")
    if launched.get("failures") or not launched.get("tasks"):
        raise RuntimeError(f"ECS launch failed: {launched.get('failures', [])}")
    task_arn = launched["tasks"][0]["taskArn"]
    print(f"Fargate task: {task_arn}; logs: {settings['log_group']}", flush=True)
    subprocess.run(["aws", "ecs", "wait", "tasks-stopped", "--cluster", settings["cluster_arn"],
                    "--tasks", task_arn, "--region", settings["region"]], check=True, cwd=PROJECT_ROOT)
    completed = command_json("aws", "ecs", "describe-tasks", "--cluster", settings["cluster_arn"],
                              "--tasks", task_arn, "--region", settings["region"], "--output", "json", "--no-cli-pager")
    task = completed["tasks"][0] if completed.get("tasks") else {}
    containers = task.get("containers", [])
    if task.get("lastStatus") != "STOPPED" or not containers or any(c.get("exitCode") != 0 for c in containers):
        raise RuntimeError(f"Clinical task failed: {task.get('stoppedReason', completed.get('failures'))}; inspect {settings['log_group']}")
    return task_arn


def run_clinical(storage, inputs, *, execution="local"):
    run_id, raw_uri, cleaned_uri = storage.locations("clinical", "UI-PRMD/Segmented")
    if execution == "fargate":
        settings = command_json("terraform", "-chdir=a2/infra/envs/dev", "output", "-json", "clinical_task")
        if settings["region"] != storage.region:
            raise ValueError("Task region does not match the deployed development buckets")
        request = clinical_task_request(settings, raw_uri, cleaned_uri)
    upload_files(inputs, raw_uri)
    details = {}
    if execution == "fargate":
        details = {"execution": "fargate", "task_arn": execute_clinical_fargate(settings, request),
                   "image": settings["image"], "log_group": settings["log_group"]}
    else:
        run_clinical_pipeline(PipelineConfig(input_uri=raw_uri, output_uri=cleaned_uri,
                                            segmented=True, source_unit="cm", sample_rate_hz=30))
    summary = verify_clinical(raw=raw_uri, cleaned=cleaned_uri, local_source=CLINICAL_DIRECTORY)
    return {"run_id": run_id, "region": storage.region, **details, **summary}


def prepare_youtube_inputs(manifest_path=None, source=None):
    # Check inference libraries before making uploads, without running inference.
    import av
    import mediapipe

    manifest_path = Path(manifest_path if manifest_path is not None else DEFAULT_MANIFEST)
    source = Path(source if source is not None else YOUTUBE_DIRECTORY)
    manifest = load_manifest(manifest_path)
    sources = validate_local_inputs(manifest, source, DEFAULT_MODEL)
    files = {"manifest.json": manifest_path}
    for video_id, video in sources.items():
        files[video.name] = video
        sidecar = source / f"{video_id}.info.json"
        files[sidecar.name] = sidecar
    return files


def run_youtube(storage, inputs):
    run_id, raw_uri, cleaned_uri = storage.locations("youtube", "youtube")
    upload_files(inputs, raw_uri)
    result = run_youtube_pipeline(PipelineConfig(input_uri=raw_uri, output_uri=cleaned_uri),
                                  manifest=f"{raw_uri}/manifest.json", model=DEFAULT_MODEL)
    summary = verify_youtube(raw=raw_uri, cleaned=cleaned_uri, local_source=YOUTUBE_DIRECTORY,
                             manifest=DEFAULT_MANIFEST, expected_pose_frames=result.pose_frames)
    return {"run_id": run_id, "region": storage.region, **summary}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pipeline", choices=("clinical", "youtube", "all"),
                        help="Select a dataset, or run clinical then YouTube")
    parser.add_argument("--execution", choices=("local", "fargate"), default="local",
                        help="Fargate currently supports the clinical pipeline only; verification runs locally")
    args = parser.parse_args(argv)
    if args.execution == "fargate" and args.pipeline != "clinical":
        parser.error("--execution fargate currently requires clinical")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    workflows = {"clinical": (prepare_clinical_inputs, run_clinical),
                 "youtube": (prepare_youtube_inputs, run_youtube)}
    if args.execution == "fargate":
        workflows["clinical"] = (prepare_clinical_inputs, partial(run_clinical, execution="fargate"))
    names = ("clinical", "youtube") if args.pipeline == "all" else (args.pipeline,)
    try:
        # Preflight every selected dataset before connecting or uploading anything.
        jobs = []
        for name in names:
            prepare, run = workflows[name]
            jobs.append((run, prepare()))
        with development_storage() as storage:
            for run, inputs in jobs:
                summary = run(storage, inputs)
                # Print each completed run immediately, even if a later dataset fails.
                print(json.dumps(summary, indent=2), flush=True)
    except Exception as exc:
        logging.getLogger(__name__).error("S3 run failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
