"""Prepare a complete input manifest, manually start a workflow, or inspect it.

Silver requests pin uploaded raw sources; gold requests pin accepted silver SUCCESS.json records.
"""

import argparse
import base64
from contextlib import closing
import hashlib
import json
from pathlib import Path
import time
from uuid import uuid4

from a2.infra.worker.verify_pipeline_s3 import local_source_files
from a2.infra.worker.workflow_worker import RUN_ID, aws_client, json_bytes, put_json, validate_request, validate_source_path
from a2.pipelines.shared.config import PROJECT_ROOT, GoldConfig
from a2.pipelines.youtube import load_manifest
from a2.pipelines.youtube_pose import DEFAULT_MANIFEST, DEFAULT_MODEL, validate_local_inputs
from .s3_runtime import command_json, development_storage


GOLD_DEFAULTS = GoldConfig(input_uri="", output_uri="")
CLINICAL_DIRECTORY = PROJECT_ROOT / "a2/data/sample-raw-data/UI-PRMD/Segmented"
YOUTUBE_DIRECTORY = PROJECT_ROOT / "a2/data/sample-raw-data/youtube"


def prepare_clinical_inputs(source=None):
    """Paired sit-to-stand Kinect position/angle files, keyed by their relative upload path."""
    return local_source_files(source if source is not None else CLINICAL_DIRECTORY)


def prepare_youtube_inputs(manifest_path=None, source=None):
    """The annotation manifest plus every video and sidecar it names, checked before upload."""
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


def prepare(s3, storage, dataset, run_id, files):
    prefix = f"uploads/{run_id}"
    # Validate identity before any upload. Uploading request.json is the commit
    # point: no run request is returned unless every versioned source was saved.
    request = {"dataset": dataset, "run_id": run_id, "manifest_uri": f"s3://{storage.raw_bucket}/{prefix}/request.json",
               "manifest_version": "pending", "manifest_sha256": "0" * 64}
    validate_request(request)
    if not files:
        raise ValueError("A complete nonempty file manifest is required")
    for relative in files:
        validate_source_path(relative)
    manifest = {"schema_version": 1, "run_id": run_id, "dataset": dataset,
                "raw_uri": f"s3://{storage.raw_bucket}/{prefix}/sources", "files": []}
    for relative, path in files.items():
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256")
            stream.seek(0)
            response = s3.put_object(Bucket=storage.raw_bucket, Key=f"{prefix}/sources/{relative}",
                                      Body=stream, IfNoneMatch="*",
                                      ChecksumSHA256=base64.b64encode(digest.digest()).decode())
        version = response.get("VersionId")
        if version in (None, "", "null"):
            raise ValueError("Raw bucket must have versioning enabled")
        manifest["files"].append({"path": relative, "version_id": version, "size": path.stat().st_size,
                                   "sha256": digest.hexdigest()})
        if len(manifest["files"]) % 100 == 0:
            print(f"Uploaded {len(manifest['files'])} manifest sources", flush=True)
    if dataset == "youtube":
        manifest["model_sha256"] = hashlib.sha256(DEFAULT_MODEL.read_bytes()).hexdigest()
    response = put_json(s3, storage.raw_bucket, prefix + "/request.json", manifest)
    if response.get("VersionId") in (None, "", "null"):
        raise ValueError("Request manifest needs an S3 version")
    request.update(manifest_version=response["VersionId"], manifest_sha256=hashlib.sha256(json_bytes(manifest)).hexdigest())
    return request


def success_reference(s3, cleaned_bucket, run_id):
    """Pin the current SUCCESS.json of an accepted run; return (reference, dataset)."""
    if not RUN_ID.fullmatch(run_id):
        raise ValueError(f"Invalid run ID: {run_id}")
    key = f"runs/{run_id}/SUCCESS.json"
    response = s3.get_object(Bucket=cleaned_bucket, Key=key)
    with closing(response["Body"]) as stream:
        content = stream.read()
    record = json.loads(content)
    if record.get("status") != "SUCCEEDED" or record.get("request", {}).get("run_id") != run_id:
        raise ValueError(f"Not an accepted run: {run_id}")
    if response.get("VersionId") in (None, "", "null"):
        raise ValueError("Cleaned bucket must have versioning enabled")
    reference = {"run_id": run_id, "uri": f"s3://{cleaned_bucket}/{key}", "version_id": response["VersionId"],
                 "sha256": hashlib.sha256(content).hexdigest(), "size": len(content)}
    return reference, record["request"]["dataset"]


def prepare_gold(s3, storage, run_id, silver_runs, previous_run=None,
                 split_seed=GOLD_DEFAULTS.split_seed, n_test=GOLD_DEFAULTS.n_test_participants):
    """Write a gold request pinning accepted silver runs; previous_run=None draws a fresh split."""
    prefix = f"uploads/{run_id}"
    request = {"dataset": "gold", "run_id": run_id, "manifest_uri": f"s3://{storage.raw_bucket}/{prefix}/request.json",
               "manifest_version": "pending", "manifest_sha256": "0" * 64}
    validate_request(request)
    if not silver_runs or len(set(silver_runs)) != len(silver_runs):
        raise ValueError("Name each accepted silver run once")
    references = []
    for silver_run in silver_runs:
        reference, dataset = success_reference(s3, storage.cleaned_bucket, silver_run)
        if dataset not in ("clinical", "youtube"):
            raise ValueError(f"{silver_run} is not a silver run")
        references.append(reference)
    previous = None
    if previous_run is not None:
        previous, dataset = success_reference(s3, storage.cleaned_bucket, previous_run)
        if dataset != "gold":
            raise ValueError(f"{previous_run} is not a gold run")
    manifest = {"schema_version": 1, "run_id": run_id, "dataset": "gold", "silver_runs": references,
                "previous_gold": previous, "split_seed": split_seed, "n_test_participants": n_test}
    response = put_json(s3, storage.raw_bucket, prefix + "/request.json", manifest)
    if response.get("VersionId") in (None, "", "null"):
        raise ValueError("Request manifest needs an S3 version")
    request.update(manifest_version=response["VersionId"], manifest_sha256=hashlib.sha256(json_bytes(manifest)).hexdigest())
    return request


def start(client, settings, request):
    validate_request(request)
    if not settings.get("state_machine_arn"):
        raise ValueError("Deploy the workflow and its pinned image first")
    return client.start_execution(stateMachineArn=settings["state_machine_arn"],
                                  name=request["run_id"] + "-" + uuid4().hex[:8], input=json.dumps(request))["executionArn"]


def status(client, arn):
    response = client.describe_execution(executionArn=arn)
    result = {"execution_arn": arn, "status": response["status"]}
    for name in ("output", "error", "cause"):
        if name in response:
            result[name] = json.loads(response[name]) if name == "output" else response[name]
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    upload = commands.add_parser("prepare")
    upload.add_argument("dataset", choices=("clinical", "youtube", "gold"))
    upload.add_argument("--run-id", required=True)
    upload.add_argument("--request-file", type=Path, required=True)
    upload.add_argument("--source-dir", type=Path, help="Local dataset directory (defaults to the cached sample)")
    upload.add_argument("--manifest", type=Path, help="YouTube annotation manifest (defaults to the curated sample)")
    upload.add_argument("--silver-runs", nargs="+", metavar="RUN_ID", help="Gold: accepted silver run IDs, one per dataset")
    split = upload.add_mutually_exclusive_group()
    split.add_argument("--previous-run", metavar="RUN_ID", help="Gold: accepted gold run whose split roles are kept")
    split.add_argument("--fresh-split", action="store_true", help="Gold: draw new split roles (first gold run only)")
    upload.add_argument("--seed", type=int, default=GOLD_DEFAULTS.split_seed, help="Gold: split seed")
    upload.add_argument("--n-test", type=int, default=GOLD_DEFAULTS.n_test_participants, help="Gold: test participants per dataset")
    launch = commands.add_parser("start")
    launch.add_argument("--request-file", type=Path, required=True)
    launch.add_argument("--wait", action="store_true")
    inspect = commands.add_parser("status")
    inspect.add_argument("execution_arn")
    args = parser.parse_args(argv)
    if args.command == "prepare" and args.dataset == "clinical" and args.manifest:
        parser.error("--manifest selects YouTube annotations; clinical uses its complete source directory")
    if args.command == "prepare" and args.dataset == "gold":
        if args.source_dir or args.manifest or not args.silver_runs:
            parser.error("gold takes --silver-runs, not --source-dir or --manifest")
        if not (args.previous_run or args.fresh_split):
            parser.error("gold needs --previous-run (keep split roles) or --fresh-split")
    elif args.command == "prepare" and (args.silver_runs or args.previous_run or args.fresh_split):
        parser.error("--silver-runs, --previous-run and --fresh-split apply only to gold")
    with development_storage() as storage:
        if args.command == "prepare" and args.dataset == "gold":
            request = prepare_gold(aws_client("s3"), storage, args.run_id, args.silver_runs,
                                   args.previous_run, args.seed, args.n_test)
        elif args.command == "prepare":
            options = {"source": args.source_dir} if args.source_dir else {}
            if args.dataset == "youtube" and args.manifest:
                options["manifest_path"] = args.manifest
            files = {"clinical": prepare_clinical_inputs, "youtube": prepare_youtube_inputs}[args.dataset](**options)
            request = prepare(aws_client("s3"), storage, args.dataset, args.run_id, files)
        if args.command == "prepare":
            path = args.request_file if args.request_file.is_absolute() else PROJECT_ROOT / args.request_file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(request, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(request, indent=2))
            return
        client = aws_client("stepfunctions")
        if args.command == "status":
            result = status(client, args.execution_arn)
        else:
            request = json.loads(args.request_file.read_text(encoding="utf-8"))
            output = "gold_workflow" if request.get("dataset") == "gold" else "workflow"
            settings = command_json("terraform", "-chdir=a2/infra/envs/dev", "output", "-json", output)
            arn = start(client, settings, request)
            print(f"Execution: {arn}", flush=True)
            result = status(client, arn)
            while args.wait and result["status"] == "RUNNING":
                time.sleep(5)
                result = status(client, arn)
        print(json.dumps(result, indent=2))
        if result["status"] not in ("RUNNING", "SUCCEEDED"):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
