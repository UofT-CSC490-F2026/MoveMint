"""Prepare a complete input manifest, manually start a workflow, or inspect it."""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import time
from uuid import uuid4

from a2.pipelines.shared.config import PROJECT_ROOT
from a2.pipelines.youtube_pose import DEFAULT_MODEL
from .run_pipeline_s3 import prepare_clinical_inputs, prepare_youtube_inputs
from .s3_runtime import command_json, environment_storage
from .workflow_worker import aws_client, json_bytes, put_json, validate_request, validate_source_path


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
    upload.add_argument("--environment", choices=("dev", "prod"), default="dev")
    upload.add_argument("dataset", choices=("clinical", "youtube"))
    upload.add_argument("--run-id", required=True)
    upload.add_argument("--request-file", type=Path, required=True)
    upload.add_argument("--source-dir", type=Path, help="Local dataset directory (defaults to the cached sample)")
    upload.add_argument("--manifest", type=Path, help="YouTube annotation manifest (defaults to the curated sample)")
    launch = commands.add_parser("start")
    launch.add_argument("--environment", choices=("dev", "prod"), default="dev")
    launch.add_argument("--request-file", type=Path, required=True)
    launch.add_argument("--wait", action="store_true")
    inspect = commands.add_parser("status")
    inspect.add_argument("--environment", choices=("dev", "prod"), default="dev")
    inspect.add_argument("execution_arn")
    args = parser.parse_args(argv)
    if args.command == "prepare" and args.dataset == "clinical" and args.manifest:
        parser.error("--manifest selects YouTube annotations; clinical uses its complete source directory")
    with environment_storage(args.environment) as storage:
        if args.command == "prepare":
            options = {"source": args.source_dir} if args.source_dir else {}
            if args.dataset == "youtube" and args.manifest:
                options["manifest_path"] = args.manifest
            files = {"clinical": prepare_clinical_inputs, "youtube": prepare_youtube_inputs}[args.dataset](**options)
            request = prepare(aws_client("s3"), storage, args.dataset, args.run_id, files)
            path = args.request_file if args.request_file.is_absolute() else PROJECT_ROOT / args.request_file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(request, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(request, indent=2))
            return
        client = aws_client("stepfunctions")
        if args.command == "status":
            result = status(client, args.execution_arn)
        else:
            settings = command_json("terraform", f"-chdir=a2/infra/envs/{args.environment}", "output", "-json", "workflow")
            request = json.loads(args.request_file.read_text(encoding="utf-8"))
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
