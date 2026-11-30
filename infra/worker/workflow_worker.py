"""Version-pinned processing, verification, and conditional publication on Fargate."""

import argparse
import base64
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import importlib
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
from urllib.parse import urlparse
from uuid import UUID

import boto3
from botocore.config import Config
import pyarrow.parquet as pq

from data_pipeline.shared.config import PipelineConfig
from data_pipeline.shared.dataset_mapper import resolve_filesystem
from data_pipeline.youtube import load_manifest, source_filename
from data_pipeline.youtube_pose import DEFAULT_MODEL
from .verify_pipeline_s3 import local_source_files, verify_clinical, verify_youtube
from data_pipeline.shared.exercise_sources import BRONZE_FILES, EXERCISE_SOURCES

# The workflow fails immediately on this exit code instead of retrying: the
# request, manifest, or sources are wrong, so a fresh attempt cannot succeed.
INVALID_INPUT_EXIT = 2
MISSING_OBJECT_CODES = ("NoSuchKey", "NoSuchVersion")


RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
SILVER_DATASETS = ("clinical", "youtube", "rehab24", "kinecal", "kinecal_fallers", *EXERCISE_SOURCES)
KINECAL_GROUPS = {"kinecal": ("HA", "NF"), "kinecal_fallers": ("FHs", "FHm")}
# Datasets with their own workflow; each workflow's IAM may write only runs with its prefix.
RUN_PREFIXES = {"gold": "gold-", "frontend": "frontend-", "training": "train-", "exercise_gold": "exercise-gold-"}
DATASETS = SILVER_DATASETS + tuple(RUN_PREFIXES)
SILVER_TABLES = ("recordings", "pose_frames", "rep_annotations")
# Folder and file of every output an accepted attempt holds, per dataset.
OUTPUT_FILES = {
    **{exercise: (f"{spec['source']}_{exercise}", {name: f"{name}.parquet" for name in SILVER_TABLES})
       for exercise, spec in EXERCISE_SOURCES.items()},
    "exercise_gold": ("exercise_gold", {name: f"{name}.parquet" for name in
                                        ("movement_features", "balance_trials", "participant_splits",
                                         "feature_dictionary")}),
    "clinical": ("ui_prmd", {name: f"{name}.parquet" for name in SILVER_TABLES}),
    "youtube": ("youtube", {name: f"{name}.parquet" for name in SILVER_TABLES}),
    "rehab24": ("rehab24", {name: f"{name}.parquet" for name in SILVER_TABLES}),
    **{dataset: (dataset, {name: f"{name}.parquet" for name in SILVER_TABLES}) for dataset in KINECAL_GROUPS},
    "gold": ("gold", {name: f"{name}.parquet" for name in ("rep_features", "rep_baselines", "participant_splits",
                                                           "movement_features", "synthetic_train_pool")}),
    "frontend": ("frontend", {name: f"{name}.parquet" for name in (
        *SILVER_TABLES, "session_calibrations", "session_rep_features", "rep_baselines")}),
    # form-analysis-model's run directory; one cv-<estimator>.csv per estimator the recipe trains
    # (sit-to-stand), or one cv.csv (per-exercise models).
    "training": ("training", {"model": "model.joblib", "report": "report.json", "report_md": "report.md",
                              "test": "test.csv", "example_input": "example-input.json",
                              "cohort_checks": "cohort-checks.csv", "cv_logistic": "cv-logistic.csv",
                              "cv_boosted_trees": "cv-boosted_trees.csv", "cv": "cv.csv"}),
}
# Cohort checks need assumed-normal cohorts; CV tables depend on the trainer and recipe.
# Gold runs before the movement sidecar have neither of its extra tables; synthetic faults are on request.
# Exercise gold before exercise_v5 kept balance trials inside movement_features.
OPTIONAL_OUTPUTS = {"training": {"cohort_checks", "cv_logistic", "cv_boosted_trees", "cv"},
                    "gold": {"movement_features", "synthetic_train_pool"},
                    "exercise_gold": {"balance_trials"}}


def aws_client(service):
    return boto3.client(service, config=Config(retries={"mode": "standard", "total_max_attempts": 3},
                                                connect_timeout=10, read_timeout=120))


def json_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def split_uri(uri):
    parsed = urlparse(uri)
    if parsed.scheme != "s3" or not parsed.netloc or not parsed.path.strip("/") or parsed.query or parsed.fragment:
        raise ValueError("Expected an S3 object URI without query parameters")
    return parsed.netloc, parsed.path.lstrip("/")


def validate_request(request):
    for field in ("run_id", "dataset", "manifest_uri", "manifest_version", "manifest_sha256"):
        if not isinstance(request.get(field), str) or not request[field]:
            raise ValueError(f"Missing request field: {field}")
    if not RUN_ID.fullmatch(request["run_id"]):
        raise ValueError("run_id must contain 1-64 letters, digits, underscores or hyphens")
    if request["dataset"] not in DATASETS:
        raise ValueError("Unknown dataset")
    for dataset, prefix in RUN_PREFIXES.items():
        if (request["dataset"] == dataset) != request["run_id"].startswith(prefix):
            raise ValueError(f"{dataset} run IDs, and only {dataset} run IDs, start with {prefix}")
    if not re.fullmatch(r"[a-f0-9]{64}", request["manifest_sha256"]):
        raise ValueError("Invalid manifest SHA-256")
    if request["manifest_version"] == "null":
        raise ValueError("A versioned manifest is required")
    split_uri(request["manifest_uri"])
    return request


def get_json(s3, bucket, key, version=None):
    options = {"Bucket": bucket, "Key": key}
    if version:
        options["VersionId"] = version
    response = s3.get_object(**options)
    with closing(response["Body"]) as stream:
        content = stream.read(2 * 1024 * 1024 + 1)
    if len(content) > 2 * 1024 * 1024:
        raise ValueError("JSON control document exceeds 2 MiB")
    return json.loads(content), content


def put_json(s3, bucket, key, value):
    # Control documents, manifests, and successful-run records are never overwritten.
    return s3.put_object(Bucket=bucket, Key=key, Body=json_bytes(value), ContentType="application/json", IfNoneMatch="*")


def validate_source_path(path):
    if (not isinstance(path, str) or not path or ":" in path or "\\" in path
            or any(part in ("", ".", "..") for part in path.split("/"))
            or PurePosixPath(path).is_absolute()):
        raise ValueError("Unsafe source path")
    return path


def load_request_manifest(s3, request, raw_bucket):
    validate_request(request)
    bucket, key = split_uri(request["manifest_uri"])
    if bucket != raw_bucket or key != f"uploads/{request['run_id']}/request.json":
        raise ValueError("Manifest must belong to this environment and run")
    manifest, content = get_json(s3, bucket, key, request["manifest_version"])
    if hashlib.sha256(content).hexdigest() != request["manifest_sha256"]:
        raise ValueError("Request manifest SHA-256 mismatch")
    if manifest.get("schema_version") != 1 or any(manifest.get(name) != request[name] for name in ("run_id", "dataset")):
        raise ValueError("Manifest identity does not match run request")
    return check_source_files(manifest, request, raw_bucket)


def check_source_files(manifest, request, raw_bucket):
    """The manifest's raw_uri is this run's upload prefix (or, for silver, a datasets/ batch) and
    every file it lists is pinned by version, size and SHA-256."""
    raw_uri = manifest.get("raw_uri")
    uploaded = f"s3://{raw_bucket}/uploads/{request['run_id']}/sources"
    existing = f"s3://{raw_bucket}/datasets/"
    if raw_uri != uploaded:
        if request["dataset"] not in SILVER_DATASETS or not isinstance(raw_uri, str) or not raw_uri.startswith(existing):
            raise ValueError("Invalid raw source prefix")
        validate_source_path(raw_uri[len(existing):])
        split_uri(raw_uri)
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("A complete nonempty file manifest is required")
    seen = set()
    for entry in files:
        path = entry.get("path", "")
        validate_source_path(path)
        if path in seen:
            raise ValueError("Unsafe or duplicate source path")
        seen.add(path)
        if (not isinstance(entry.get("version_id"), str) or entry["version_id"] in ("", "null")
                or not re.fullmatch(r"[a-f0-9]{64}", entry.get("sha256", ""))
                or type(entry.get("size")) is not int or entry["size"] < 0):
            raise ValueError("Each source needs a version, size and SHA-256")
    return manifest


def download_pinned(s3, bucket, key, entry, path):
    """Save one pinned object version; fail unless its size and SHA-256 match the entry."""
    response = s3.get_object(Bucket=bucket, Key=key, VersionId=entry["version_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    with closing(response["Body"]) as stream, path.open("wb") as target:
        for chunk in stream.iter_chunks(1024 * 1024):
            target.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    if size != entry["size"] or digest.hexdigest() != entry["sha256"]:
        raise ValueError(f"Source checksum/size mismatch: {key}")
    return path


def silver_source_files(root, dataset):
    """Relative paths that must be present in the pinned silver source set."""
    if dataset == "rehab24":
        from data_pipeline.rehab24 import source_files
        return source_files(root)
    if dataset in EXERCISE_SOURCES:
        return BRONZE_FILES
    if dataset in KINECAL_GROUPS:
        return {"register.csv", "inventory.json"}
    if dataset == "clinical":
        return set(local_source_files(root))
    curated = load_manifest(root / "manifest.json")
    expected = {"manifest.json"}
    for source in curated["sources"]:
        sidecar = f"{source['video_id']}.info.json"
        info = json.loads((root / sidecar).read_text(encoding="utf-8"))
        expected.update((sidecar, source_filename(info, source["video_id"])))
    return expected


@contextmanager
def staged_sources(s3, manifest, expected_files=None):
    """Download every pinned source; expected_files(root) names the complete file set (default: silver)."""
    bucket, prefix = split_uri(manifest["raw_uri"])
    with tempfile.TemporaryDirectory(prefix="movemint-workflow-") as directory:
        root = Path(directory)
        for entry in manifest["files"]:
            download_pinned(s3, bucket, f"{prefix}/{entry['path']}", entry, root / entry["path"])
        if expected_files is None:
            expected = silver_source_files(root, manifest["dataset"])
        else:
            expected = expected_files(root)
        if expected != {entry["path"] for entry in manifest["files"]}:
            raise ValueError("Manifest file set does not match the selected dataset")
        yield root


def upload(s3, bucket, key, path):
    """Create one object from a local file; refuses to replace an existing key."""
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256")
        stream.seek(0)
        s3.put_object(Bucket=bucket, Key=key, Body=stream, IfNoneMatch="*",
                      ChecksumSHA256=base64.b64encode(digest.digest()).decode())


def object_info(s3, uri, version=None):
    bucket, key = split_uri(uri)
    options = {"Bucket": bucket, "Key": key}
    if version:
        options["VersionId"] = version
    response = s3.get_object(**options)
    with closing(response["Body"]) as body:
        digest = hashlib.file_digest(body, "sha256").hexdigest()
    if response.get("VersionId") in (None, "", "null"):
        raise ValueError("Output versioning is required")
    return {"uri": uri, "version_id": response["VersionId"], "sha256": digest, "size": response["ContentLength"]}


def attempt_location(request, attempt_id, cleaned_bucket):
    if str(UUID(attempt_id)) != attempt_id:
        raise ValueError("Expected a UUID attempt ID")
    return f"s3://{cleaned_bucket}/runs/{request['run_id']}/attempts/{attempt_id}"


def check_identity(document, request, attempt_id):
    if document.get("request") != request or document.get("attempt_id") != attempt_id:
        raise ValueError("Attempt receipt does not match the request")


def output_tables(dataset):
    """Output folder and output names that an accepted attempt of this dataset contains."""
    folder, files = OUTPUT_FILES[dataset]
    return folder, tuple(files)


def output_uri(output, dataset, name):
    folder, files = OUTPUT_FILES[dataset]
    return f"{output}/{folder}/{files[name]}"


def check_outputs(document, request, output):
    dataset = request["dataset"]
    names = set(OUTPUT_FILES[dataset][1])
    present = set(document.get("outputs", {}))
    if not names - OPTIONAL_OUTPUTS.get(dataset, set()) <= present <= names:
        raise ValueError("Receipt must identify every output of this dataset")
    for name, entry in document["outputs"].items():
        if (entry.get("uri") != output_uri(output, dataset, name)
                or not isinstance(entry.get("version_id"), str) or entry["version_id"] in ("", "null")
                or not re.fullmatch(r"[a-f0-9]{64}", entry.get("sha256", ""))
                or type(entry.get("size")) is not int or entry["size"] < 0):
            raise ValueError("Output reference must identify this attempt's versioned table")


def success_uri(cleaned_bucket, run_id):
    return f"s3://{cleaned_bucket}/runs/{run_id}/SUCCESS.json"


def check_reference(ref, cleaned_bucket):
    """A pinned SUCCESS.json reference: run ID, URI, version, size and SHA-256."""
    if (not isinstance(ref, dict) or set(ref) != {"run_id", "uri", "version_id", "sha256", "size"}
            or not isinstance(ref["run_id"], str) or not RUN_ID.fullmatch(ref["run_id"])
            or ref["uri"] != success_uri(cleaned_bucket, ref["run_id"])
            or not isinstance(ref["version_id"], str) or ref["version_id"] in ("", "null")
            or not isinstance(ref["sha256"], str) or len(ref["sha256"]) != 64
            or type(ref["size"]) is not int or ref["size"] < 0):
        raise ValueError("Each input run needs a pinned SUCCESS.json version, size and SHA-256")
    return ref


def read_success(s3, ref, cleaned_bucket):
    """Read a pinned success record and check that it names its own accepted outputs."""
    bucket, key = split_uri(ref["uri"])
    record, content = get_json(s3, bucket, key, ref["version_id"])
    if len(content) != ref["size"] or hashlib.sha256(content).hexdigest() != ref["sha256"]:
        raise ValueError(f"Success record changed: {ref['uri']}")
    request = validate_request(dict(record.get("request") or {}))
    if record.get("status") != "SUCCEEDED" or request["run_id"] != ref["run_id"]:
        raise ValueError(f"Not an accepted run: {ref['run_id']}")
    output = attempt_location(request, record.get("accepted_attempt", ""), cleaned_bucket)
    if record.get("accepted_output_uri") != output:
        raise ValueError(f"Success record does not point at its accepted attempt: {ref['run_id']}")
    check_outputs(record, request, output)
    return record


def process(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    with staged_sources(s3, manifest) as root:
        config = PipelineConfig(input_uri=str(root), output_uri=output, segmented=True, source_unit="cm", sample_rate_hz=30)
        if request["dataset"] in EXERCISE_SOURCES:
            from .exercise_worker import build_silver
            build_silver(root, request["dataset"], output)
        elif request["dataset"] == "clinical":
            from data_pipeline.clinical import run_pipeline
            run_pipeline(config)
        elif request["dataset"] in KINECAL_GROUPS:
            from .kinecal_worker import build_silver
            build_silver(root, request["dataset"], output)
        elif request["dataset"] == "rehab24":
            from .rehab24_worker import build_silver
            build_silver(root, manifest, output)
        else:
            from data_pipeline.youtube_pose import run_pipeline
            if hashlib.sha256(DEFAULT_MODEL.read_bytes()).hexdigest() != manifest.get("model_sha256"):
                raise ValueError("Packaged pose model does not match request")
            curated = load_manifest(root / "manifest.json")
            sources = {}
            for source in curated["sources"]:
                video_id = source["video_id"]
                info = json.loads((root / f"{video_id}.info.json").read_text(encoding="utf-8"))
                sources[video_id] = manifest["raw_uri"] + "/" + source_filename(info, video_id)
            result = run_pipeline(config, manifest=root / "manifest.json", source_video_uris=sources)
            filesystem, path = resolve_filesystem(output + "/inference_pose_frames.parquet")
            pq.write_table(result.pose_frames, path, filesystem=filesystem, compression="zstd")
    dataset = request["dataset"]
    outputs = {name: object_info(s3, output_uri(output, dataset, name)) for name in SILVER_TABLES}
    receipt = {"request": request, "attempt_id": attempt_id, "outputs": outputs, "image": os.environ.get("WORKFLOW_IMAGE", "local")}
    if request["dataset"] == "youtube":
        receipt["inference"] = object_info(s3, output + "/inference_pose_frames.parquet")
    put_json(s3, bucket, prefix + "/processed.json", receipt)


def verify(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    receipt, _ = get_json(s3, bucket, prefix + "/processed.json")
    check_identity(receipt, request, attempt_id)
    check_outputs(receipt, request, output)
    for entry in receipt["outputs"].values():
        if object_info(s3, entry["uri"]) != entry:
            raise ValueError("Processed output changed before verification")
    with staged_sources(s3, manifest) as root:
        if request["dataset"] in EXERCISE_SOURCES:
            from .exercise_worker import verify_silver
            summary = verify_silver(root, request["dataset"], output)
        elif request["dataset"] == "clinical":
            summary = verify_clinical(raw=manifest["raw_uri"], cleaned=output, local_source=root, sources_pinned=True)
        elif request["dataset"] in KINECAL_GROUPS:
            from .kinecal_worker import verify_silver
            summary = verify_silver(root, request["dataset"], output)
        elif request["dataset"] == "rehab24":
            from .rehab24_worker import verify_silver
            summary = verify_silver(root, manifest, output)
        else:
            inference = receipt["inference"]
            if inference["uri"] != output + "/inference_pose_frames.parquet":
                raise ValueError("Inference reference must belong to this attempt")
            if object_info(s3, inference["uri"]) != inference:
                raise ValueError("Inference reference changed before verification")
            filesystem, path = resolve_filesystem(inference["uri"])
            summary = verify_youtube(raw=manifest["raw_uri"], cleaned=output, local_source=root,
                                     manifest=root / "manifest.json", expected_pose_frames=pq.read_table(path, filesystem=filesystem),
                                     sources_pinned=True)
    report = {**receipt, "verified": True, "summary": summary,
              "verified_at": datetime.now(timezone.utc).isoformat()}
    put_json(s3, bucket, prefix + "/verified.json", report)


def record_success(s3, request, attempt_id, output):
    bucket, prefix = split_uri(output)
    report, _ = get_json(s3, bucket, prefix + "/verified.json")
    check_identity(report, request, attempt_id)
    check_outputs(report, request, output)
    if report.get("verified") is not True or not report.get("outputs"):
        raise ValueError("Only verified outputs can be published")
    record = {"schema_version": 1, "status": "SUCCEEDED", "request": request,
              "accepted_attempt": attempt_id, "accepted_output_uri": output,
              "verification": object_info(s3, output + "/verified.json"),
              "outputs": report["outputs"], "summary": report["summary"], "image": report["image"]}
    key = f"runs/{request['run_id']}/SUCCESS.json"
    try:
        put_json(s3, bucket, key, record)
        return record
    except s3.exceptions.ClientError as error:
        if error.response.get("Error", {}).get("Code") not in ("PreconditionFailed", "412"):
            raise
        existing, _ = get_json(s3, bucket, key)
        if existing.get("request") != request or existing.get("status") != "SUCCEEDED":
            raise ValueError("run_id already accepted a different request") from error
        return existing  # Concurrent/duplicate publication retains the first verified winner.


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("process", "verify", "record"))
    for name in ("run-id", "dataset", "manifest-uri", "manifest-version", "manifest-sha256", "attempt-id"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    request = {name: getattr(args, name) for name in ("run_id", "dataset", "manifest_uri", "manifest_version", "manifest_sha256")}
    s3 = aws_client("s3")
    try:
        validate_request(request)
        stages = {"process": process, "verify": verify}
        if request["dataset"] in RUN_PREFIXES:
            # Each dataset with its own workflow has a worker module with the same three entry points.
            worker = importlib.import_module(f".{request['dataset']}_worker", __package__)
            manifest = worker.load_manifest(s3, request, os.environ["RAW_BUCKET"], os.environ["CLEANED_BUCKET"])
            stages = {"process": worker.process, "verify": worker.verify}
        else:
            manifest = load_request_manifest(s3, request, os.environ["RAW_BUCKET"])
        output = attempt_location(request, args.attempt_id, os.environ["CLEANED_BUCKET"])
        if args.stage == "record":
            print(json.dumps(record_success(s3, request, args.attempt_id, output), indent=2))
        else:
            stages[args.stage](s3, request, manifest, args.attempt_id, output)
            logging.info("%s completed: %s", args.stage, output)
    except (ValueError, s3.exceptions.ClientError) as error:
        if isinstance(error, s3.exceptions.ClientError) and error.response.get("Error", {}).get("Code") not in MISSING_OBJECT_CODES:
            raise  # Throttling, access, and network errors may succeed on a fresh attempt.
        logging.error("%s rejected invalid input: %s", args.stage, error)
        raise SystemExit(INVALID_INPUT_EXIT) from error


if __name__ == "__main__":
    main()
