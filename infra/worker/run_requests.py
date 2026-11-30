"""Build version-pinned run requests; shared by the operator CLI and the cloud chain."""

import base64
from contextlib import closing
import hashlib
import json
from pathlib import Path
import tempfile

from botocore.exceptions import ClientError

from data_pipeline.shared.config import GoldConfig
from data_pipeline.youtube_pose import DEFAULT_MANIFEST, DEFAULT_MODEL
from .workflow_worker import (
    OUTPUT_FILES, RUN_ID, SILVER_DATASETS, download_pinned, get_json, json_bytes, load_request_manifest,
    read_success, split_uri, validate_request, validate_source_path,
)


GOLD_DEFAULTS = GoldConfig(input_uri="", output_uri="")


def create_once(s3, bucket, key, body, **options):
    """Create an object and return its version; an identical existing object is reused (a retry)."""
    try:
        response = s3.put_object(Bucket=bucket, Key=key, Body=body, IfNoneMatch="*", **options)
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "PreconditionFailed":
            raise
        response = s3.get_object(Bucket=bucket, Key=key)
        with closing(response["Body"]) as stream:
            existing = stream.read()
        if existing != (body if isinstance(body, bytes) else Path(body.name).read_bytes()):
            raise ValueError(f"s3://{bucket}/{key} already exists with different content; use a new run ID") from error
    if response.get("VersionId") in (None, "", "null"):
        raise ValueError(f"s3://{bucket} must have versioning enabled")
    return response["VersionId"]


def pending_request(storage, dataset, run_id):
    """A checked request for run_id whose manifest is not published yet."""
    return validate_request({"dataset": dataset, "run_id": run_id,
                             "manifest_uri": f"s3://{storage.raw_bucket}/uploads/{run_id}/request.json",
                             "manifest_version": "pending", "manifest_sha256": "0" * 64})


def source_request(storage, dataset, run_id, source_prefix):
    request = pending_request(storage, dataset, run_id)
    manifest = {"schema_version": 1, "run_id": run_id, "dataset": dataset,
                "raw_uri": f"s3://{storage.raw_bucket}/{source_prefix}", "files": []}
    return request, manifest


def publish_manifest(s3, storage, request, manifest):
    """Store the request manifest once and pin its version and SHA-256 in the request."""
    content = json_bytes(manifest)
    if len(content) > 2 * 1024 * 1024:
        raise ValueError("Request manifest exceeds 2 MiB")
    version = create_once(s3, storage.raw_bucket, f"uploads/{request['run_id']}/request.json", content,
                          ContentType="application/json")
    return {**request, "manifest_version": version, "manifest_sha256": hashlib.sha256(content).hexdigest()}


def publish_source_request(s3, storage, request, manifest):
    if request["dataset"] in ("youtube", "rehab24"):
        manifest["model_sha256"] = hashlib.sha256(DEFAULT_MODEL.read_bytes()).hexdigest()
    return publish_manifest(s3, storage, request, manifest)


def upload_file(s3, bucket, key, path):
    """Upload a local file once; return its pinned {version_id, size, sha256}."""
    with Path(path).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256")
        stream.seek(0)
        version = create_once(s3, bucket, key, stream, ChecksumSHA256=base64.b64encode(digest.digest()).decode())
    return {"version_id": version, "size": Path(path).stat().st_size, "sha256": digest.hexdigest()}


def pin_object(s3, bucket, key):
    """{version_id, size, sha256} of an object's current version, without downloading it when S3 stored
    a full-object SHA-256 at upload (upload_file and seed do); otherwise the bytes are hashed."""
    head = s3.head_object(Bucket=bucket, Key=key, ChecksumMode="ENABLED")
    if head.get("VersionId") in (None, "", "null"):
        raise ValueError(f"s3://{bucket} must have versioning enabled")
    checksum = head.get("ChecksumSHA256")
    if checksum and "-" not in checksum and head.get("ChecksumType", "FULL_OBJECT") == "FULL_OBJECT":
        return {"version_id": head["VersionId"], "size": head["ContentLength"],
                "sha256": base64.b64decode(checksum).hex()}
    response = s3.get_object(Bucket=bucket, Key=key, VersionId=head["VersionId"])
    with closing(response["Body"]) as stream:
        digest = hashlib.file_digest(stream, "sha256")
    return {"version_id": head["VersionId"], "size": head["ContentLength"], "sha256": digest.hexdigest()}


def seed(s3, storage, prefix, files, provenance):
    """Copy a reviewed source set once under raw/datasets/<prefix>/, with SHA-256 checksums.

    <prefix>.seed.json records where the copy came from (provenance) and pins every file; it sits
    beside the batch so the batch keeps exactly the source files.
    """
    prefix = validate_source_path(prefix.rstrip("/"))
    if not prefix.startswith("datasets/") or not files:
        raise ValueError("Seed a nonempty file set under datasets/ in the raw bucket")
    entries = [{"path": relative, **upload_file(s3, storage.raw_bucket, f"{prefix}/{validate_source_path(relative)}", path)}
               for relative, path in sorted(files.items())]
    record = {"schema_version": 1, "prefix": prefix, **provenance, "files": entries}
    create_once(s3, storage.raw_bucket, f"{prefix}.seed.json", json_bytes(record), ContentType="application/json")
    return record


def copy_run_sources(s3, storage, run_id, prefix, provenance, dataset):
    """Copy an accepted silver run's pinned sources inside S3 to raw/datasets/<prefix>/, then record them.

    For sources whose only copy is a past run's upload (YouTube videos are not in git): nothing
    passes through the machine running this. Each copy must keep its source's SHA-256.
    """
    prefix = validate_source_path(prefix.rstrip("/"))
    if not prefix.startswith("datasets/"):
        raise ValueError("Copy sources under datasets/ in the raw bucket")
    reference = accepted_reference(s3, storage, run_id, dataset)  # also refuses a run of another dataset
    record, _ = get_json(s3, *split_uri(reference["uri"]), reference["version_id"])
    manifest = load_request_manifest(s3, record["request"], storage.raw_bucket)
    source_bucket, source_prefix = split_uri(manifest["raw_uri"])
    entries = []
    for entry in sorted(manifest["files"], key=lambda item: item["path"]):
        key = f"{prefix}/{entry['path']}"
        try:
            existing = pin_object(s3, storage.raw_bucket, key)
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                raise
            s3.copy_object(Bucket=storage.raw_bucket, Key=key, ChecksumAlgorithm="SHA256",
                           CopySource={"Bucket": source_bucket, "Key": f"{source_prefix}/{entry['path']}",
                                       "VersionId": entry["version_id"]})
            existing = pin_object(s3, storage.raw_bucket, key)
        if existing["sha256"] != entry["sha256"] or existing["size"] != entry["size"]:
            raise ValueError(f"s3://{storage.raw_bucket}/{key} differs from {run_id}'s pinned source; use a new prefix")
        entries.append({"path": entry["path"], **existing})
    record = {"schema_version": 1, "prefix": prefix, **provenance, "dataset": dataset,
              "copied_from": {"run_id": run_id, "success_record": reference, "raw_uri": manifest["raw_uri"]},
              "files": entries}
    create_once(s3, storage.raw_bucket, f"{prefix}.seed.json", json_bytes(record), ContentType="application/json")
    return record


def prepare(s3, storage, dataset, run_id, files, extra=None):
    """Upload every source file under uploads/<run_id>/sources/, then publish the pinned request."""
    prefix = f"uploads/{run_id}"
    request, manifest = source_request(storage, dataset, run_id, prefix + "/sources")
    if not files:
        raise ValueError("A complete nonempty file manifest is required")
    for relative in files:
        validate_source_path(relative)
    manifest.update(extra or {})
    for relative, path in files.items():
        entry = upload_file(s3, storage.raw_bucket, f"{prefix}/sources/{relative}", path)
        manifest["files"].append({"path": relative, **entry})
        if len(manifest["files"]) % 100 == 0:
            print(f"Uploaded {len(manifest['files'])} manifest sources", flush=True)
    return publish_source_request(s3, storage, request, manifest)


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


def accepted_dataset(s3, storage, run_id):
    """Dataset of an accepted run, or None if the run has no SUCCESS.json."""
    try:
        return success_reference(s3, storage.cleaned_bucket, run_id)[1]
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            return None
        raise


def accepted_inputs(s3, storage, run_id):
    """The pinned request manifest an accepted run was built from."""
    record, _ = get_json(s3, storage.cleaned_bucket, f"runs/{run_id}/SUCCESS.json")
    request = record["request"]
    validate_request(request)
    bucket, key = split_uri(request["manifest_uri"])
    if bucket != storage.raw_bucket or key != f"uploads/{run_id}/request.json":
        raise ValueError(f"{run_id}'s request manifest is not in this environment")
    manifest, content = get_json(s3, bucket, key, request["manifest_version"])
    if hashlib.sha256(content).hexdigest() != request["manifest_sha256"]:
        raise ValueError(f"{run_id}'s request manifest SHA-256 mismatch")
    return manifest


def accepted_reference(s3, storage, run_id, dataset):
    """Pinned SUCCESS.json reference to an accepted run of the given dataset (None passes through)."""
    if run_id is None:
        return None
    reference, found = success_reference(s3, storage.cleaned_bucket, run_id)
    if found != dataset:
        raise ValueError(f"{run_id} is not a {dataset} run")
    return reference


def promote(s3, storage, run_id, destination):
    """Copy a registered training run's files into destination with a cloud-run.json record.

    Files are downloaded to a sibling temporary folder and checked against the run's pinned
    checksums, then renamed into place, so a failure leaves no partial model folder.
    """
    destination = Path(destination)
    if destination.exists():
        raise ValueError(f"{destination} already exists; choose a new name")
    reference = accepted_reference(s3, storage, run_id, "training")
    record = read_success(s3, reference, storage.cleaned_bucket)
    if record["summary"].get("status") != "registered":
        raise ValueError(f"{run_id} failed its gate (rejected); only registered runs are promoted")
    _, names = OUTPUT_FILES["training"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".promote-", dir=destination.parent) as directory:
        staging = Path(directory) / destination.name
        for name, entry in record["outputs"].items():
            download_pinned(s3, *split_uri(entry["uri"]), entry, staging / names[name])
        summary = record["summary"]
        provenance = {"run_id": run_id, "success_record": reference, "image": record["image"],
                      "gold_run_id": summary["gold_run_id"], "baseline_run": summary["baseline_run"],
                      "gate": summary["gate"], "selected_model": summary["selected_model"],
                      "files": {names[name]: entry["sha256"] for name, entry in sorted(record["outputs"].items())}}
        (staging / "cloud-run.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
        staging.rename(destination)
    return provenance


def prepare_gold(s3, storage, run_id, silver_runs, previous_run=None,
                 split_seed=GOLD_DEFAULTS.split_seed, n_test=GOLD_DEFAULTS.n_test_participants, *, dataset="gold",
                 synthetic=None, youtube_manifest=None):
    """Write a gold request pinning accepted silver runs; previous_run=None draws a fresh split.

    synthetic (generator settings, e.g. TRAIN_POOL_DEFAULTS) also makes synthetic faults from
    train-pool reps; the YouTube manifest it needs is uploaded and pinned with the request."""
    if dataset not in ("gold", "exercise_gold"):
        raise ValueError("Unsupported gold workflow")
    if synthetic is not None:
        from .gold_worker import validate_synthetic_settings

        if dataset != "gold":
            raise ValueError("Only sit-to-stand gold makes synthetic faults")
        validate_synthetic_settings(synthetic)
        youtube_manifest = prepare_training_inputs(youtube_manifest)["youtube_manifest.json"]
    request = pending_request(storage, dataset, run_id)
    if not silver_runs or len(set(silver_runs)) != len(silver_runs):
        raise ValueError("Name each accepted silver run once")
    references = []
    for silver_run in silver_runs:
        reference, silver_dataset = success_reference(s3, storage.cleaned_bucket, silver_run)
        if silver_dataset not in SILVER_DATASETS:
            raise ValueError(f"{silver_run} is not a silver run")
        references.append(reference)
    manifest = {"schema_version": 1, "run_id": run_id, "dataset": dataset, "silver_runs": references,
                "previous_gold": accepted_reference(s3, storage, previous_run, dataset),
                "split_seed": split_seed, "n_test_participants": n_test}
    if dataset == "gold":
        manifest["synthetic"] = synthetic
    if synthetic is not None:
        prefix = f"uploads/{run_id}/sources"
        entry = upload_file(s3, storage.raw_bucket, f"{prefix}/youtube_manifest.json", youtube_manifest)
        manifest.update(raw_uri=f"s3://{storage.raw_bucket}/{prefix}",
                        files=[{"path": "youtube_manifest.json", **entry}])
    return publish_manifest(s3, storage, request, manifest)


def prepare_training_inputs(youtube_manifest=None):
    """The YouTube annotation manifest, which tells the trainer which participants are AI-generated."""
    path = Path(youtube_manifest if youtube_manifest is not None else DEFAULT_MANIFEST)
    if not path.is_file():
        raise ValueError(f"Missing training input: {path}")
    return {"youtube_manifest.json": path}


def prepare_training(s3, storage, run_id, gold_run_id, recipe, *, baseline_run_id, exercise_id="sit_to_stand",
                     youtube_manifest=None, gate_tolerance=None):
    """Pin the gold run, manifest, recipe and frozen baseline; the request is checked before any upload.

    Exercises the exercise_model trainer supports (shoulder_abduction) train on an accepted
    exercise_gold run and pin only their recipe; sit-to-stand pins the YouTube manifest."""
    from . import exercise_training
    from .training_worker import DEFAULT_GATE_TOLERANCE, TRAINER, validate_training_request

    trainer = exercise_training.TRAINER if exercise_id in exercise_training.EXERCISES else TRAINER
    gold_dataset = "exercise_gold" if trainer == exercise_training.TRAINER else "gold"
    gold_run = accepted_reference(s3, storage, gold_run_id, gold_dataset)
    baseline_run = accepted_reference(s3, storage, baseline_run_id, "training")
    if baseline_run is not None:  # checked now, before the request uses up run_id
        try:
            summary = read_success(s3, baseline_run, storage.cleaned_bucket)["summary"]
        except (KeyError, ValueError) as error:
            raise ValueError(f"Baseline {baseline_run_id} is not a usable training run: {error}") from error
        if summary.get("trainer") != trainer:
            raise ValueError(f"Baseline {baseline_run_id} was trained by {summary.get('trainer')!r}, "
                             f"not the {trainer} trainer")
        if summary.get("exercise_id", "sit_to_stand") != exercise_id:
            raise ValueError(f"Baseline {baseline_run_id} is a {summary.get('exercise_id')} model, not {exercise_id}")
    extra = {"gold_run": gold_run, "trainer": trainer, "exercise_id": exercise_id, "recipe": recipe,
             "baseline_run": baseline_run,
             "gate_tolerance": DEFAULT_GATE_TOLERANCE if gate_tolerance is None else gate_tolerance}
    validate_training_request(extra)
    if trainer == exercise_training.TRAINER:
        with tempfile.TemporaryDirectory(prefix="movemint-exercise-recipe-") as directory:
            return prepare(s3, storage, "training", run_id, exercise_training.request_files(recipe, directory), extra)
    return prepare(s3, storage, "training", run_id, prepare_training_inputs(youtube_manifest), extra)
