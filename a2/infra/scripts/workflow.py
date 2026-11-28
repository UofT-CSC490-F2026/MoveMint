"""Prepare a complete input manifest, manually start a workflow, or inspect it.

Silver and frontend requests pin uploaded raw sources; gold requests pin accepted silver
SUCCESS.json records; training requests pin an accepted gold run, the YouTube annotation
manifest and a form-analysis-model recipe. Requests that build on an earlier run pin that
run's SUCCESS.json too.
"""

import argparse
import base64
from contextlib import closing
import hashlib
import json
from pathlib import Path
import tempfile
import time
from uuid import uuid4

from a2.infra.worker.verify_pipeline_s3 import local_source_files
from a2.infra.worker.workflow_worker import (
    KINECAL_GROUPS, RUN_ID, RUN_PREFIXES, SILVER_DATASETS, aws_client, download_pinned, json_bytes, object_info, put_json,
    silver_source_files,
    validate_request, validate_source_path,
)
from a2.pipelines.shared.config import PROJECT_ROOT, FrontendConfig, GoldConfig
from a2.pipelines.youtube import load_manifest
from a2.pipelines.youtube_pose import DEFAULT_MANIFEST, DEFAULT_MODEL, validate_local_inputs
from .s3_runtime import command_json, environment_storage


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


def prepare_frontend_inputs(source=None):
    """Every landed <participant_id>/<session_id>.json session, checked before upload."""
    from a2.infra.worker.frontend_worker import landed_files

    source = Path(source if source is not None else FrontendConfig.load().landing_uri)
    return {relative: source / relative for relative in sorted(landed_files(source))}


def prepare_training_inputs(youtube_manifest=None):
    """The YouTube annotation manifest, which tells the trainer which participants are AI-generated."""
    path = Path(youtube_manifest if youtube_manifest is not None else DEFAULT_MANIFEST)
    if not path.is_file():
        raise ValueError(f"Missing training input: {path}")
    return {"youtube_manifest.json": path}


def training_recipe(args):
    """The request recipe: the app's default recipe, with any options the caller changed."""
    from a2.infra.worker.training_worker import default_recipe

    recipe = default_recipe()
    for name in ("train_sources", "selection_source", "fit_assumed_normal", "model", "seed"):
        if getattr(args, name, None) is not None:
            recipe[name] = list(args.train_sources) if name == "train_sources" else getattr(args, name)
    return recipe


def prepare_training(s3, storage, run_id, gold_run_id, recipe, *, baseline_run_id, exercise_id="sit_to_stand",
                     youtube_manifest=None, gate_tolerance=None):
    """Pin the gold run, manifest, recipe and frozen baseline; the request is checked before any upload."""
    from a2.infra.worker.training_worker import DEFAULT_GATE_TOLERANCE, TRAINER, validate_training_request

    gold_run = accepted_reference(s3, storage, gold_run_id, "gold")
    extra = {"gold_run": gold_run, "trainer": TRAINER, "exercise_id": exercise_id, "recipe": recipe,
             "baseline_run": accepted_reference(s3, storage, baseline_run_id, "training"),
             "gate_tolerance": DEFAULT_GATE_TOLERANCE if gate_tolerance is None else gate_tolerance}
    validate_training_request(extra)
    return prepare(s3, storage, "training", run_id, prepare_training_inputs(youtube_manifest), extra)


def prepare_kinecal(s3, storage, dataset, run_id):
    """Upload the register and inventory; the Fargate workers fetch the pinned frames."""
    from a2.pipelines.kinecal import VERSION_PREFIX, _get, build_inventory

    register = _get(VERSION_PREFIX + "register.csv")
    inventory = build_inventory(register.decode("utf-8-sig"), KINECAL_GROUPS[dataset])
    with tempfile.TemporaryDirectory(prefix="movemint-kinecal-") as directory:
        root = Path(directory)
        (root / "register.csv").write_bytes(register)
        (root / "inventory.json").write_bytes(json_bytes(inventory))
        return prepare(s3, storage, dataset, run_id, {path.name: path for path in sorted(root.iterdir())})


def prepare_from_s3(s3, storage, dataset, run_id, prefix):
    """Pin a reviewed batch already uploaded under raw/datasets/."""
    prefix = validate_source_path(prefix.rstrip("/"))
    if not prefix.startswith("datasets/") or dataset not in SILVER_DATASETS:
        raise ValueError("S3 silver sources must be under datasets/ in the environment's raw bucket")
    request, manifest = source_request(storage, dataset, run_id, prefix)
    folder = prefix + "/"
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=storage.raw_bucket, Prefix=folder):
        for item in page.get("Contents", []):
            key = item["Key"]
            if key.endswith("/") and item["Size"] == 0:
                continue
            path = validate_source_path(key[len(folder):])
            entry = object_info(s3, f"s3://{storage.raw_bucket}/{key}")
            manifest["files"].append({"path": path, **{name: entry[name] for name in ("version_id", "size", "sha256")}})
    if not manifest["files"]:
        raise ValueError("No source files under the S3 batch prefix")
    entries = {entry["path"]: entry for entry in manifest["files"]}
    if dataset == "clinical":
        positions = {path for path in entries if path.startswith("Kinect/Positions/m05_") and path.endswith("_positions.txt")}
        paired = {path.replace("Kinect/Positions/", "Kinect/Angles/", 1).removesuffix("_positions.txt") + "_angles.txt"
                  for path in positions}
        if not positions or set(entries) != positions | paired:
            raise ValueError("Clinical batch requires matching sit-to-stand position and angle files")
    else:
        with tempfile.TemporaryDirectory(prefix="movemint-batch-") as directory:
            root = Path(directory)
            if dataset == "youtube":
                for path, entry in entries.items():
                    if path == "manifest.json" or path.endswith(".info.json"):
                        download_pinned(s3, storage.raw_bucket, folder + path, entry, root / path)
            try:
                if dataset == "youtube":
                    from a2.pipelines.adapters.youtube_pose import YouTubePoseMapper

                    YouTubePoseMapper(load_manifest(root / "manifest.json"), root, DEFAULT_MODEL)
                expected = silver_source_files(root, dataset)
            except FileNotFoundError as error:
                raise ValueError("S3 batch is missing a manifest or video sidecar") from error
            if expected != set(entries):
                raise ValueError("Manifest file set does not match the selected dataset")
    return publish_source_request(s3, storage, request, manifest)


def source_request(storage, dataset, run_id, source_prefix):
    request = {"dataset": dataset, "run_id": run_id,
               "manifest_uri": f"s3://{storage.raw_bucket}/uploads/{run_id}/request.json",
               "manifest_version": "pending", "manifest_sha256": "0" * 64}
    validate_request(request)
    manifest = {"schema_version": 1, "run_id": run_id, "dataset": dataset,
                "raw_uri": f"s3://{storage.raw_bucket}/{source_prefix}", "files": []}
    return request, manifest


def publish_source_request(s3, storage, request, manifest):
    if request["dataset"] == "youtube":
        manifest["model_sha256"] = hashlib.sha256(DEFAULT_MODEL.read_bytes()).hexdigest()
    content = json_bytes(manifest)
    if len(content) > 2 * 1024 * 1024:
        raise ValueError("Request manifest exceeds 2 MiB")
    response = put_json(s3, storage.raw_bucket, f"uploads/{request['run_id']}/request.json", manifest)
    if response.get("VersionId") in (None, "", "null"):
        raise ValueError("Request manifest needs an S3 version")
    return {**request, "manifest_version": response["VersionId"],
            "manifest_sha256": hashlib.sha256(content).hexdigest()}


def prepare(s3, storage, dataset, run_id, files, extra=None):
    prefix = f"uploads/{run_id}"
    request, manifest = source_request(storage, dataset, run_id, prefix + "/sources")
    if not files:
        raise ValueError("A complete nonempty file manifest is required")
    for relative in files:
        validate_source_path(relative)
    manifest.update(extra or {})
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
        if dataset not in SILVER_DATASETS:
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


def accepted_reference(s3, storage, run_id, dataset):
    """Pinned SUCCESS.json reference to an accepted run of the given dataset (None passes through)."""
    if run_id is None:
        return None
    reference, found = success_reference(s3, storage.cleaned_bucket, run_id)
    if found != dataset:
        raise ValueError(f"{run_id} is not a {dataset} run")
    return reference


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


def workflow_settings(dataset, environment="dev"):
    """Terraform settings of the state machine that runs this dataset's requests."""
    if dataset in RUN_PREFIXES:
        workflows = command_json("terraform", f"-chdir=a2/infra/envs/{environment}", "output", "-json", "pipeline_workflows")
        return workflows.get(dataset) or {}
    return command_json("terraform", f"-chdir=a2/infra/envs/{environment}", "output", "-json", "workflow")


def check_prepare_options(parser, args):
    """Each dataset accepts only its own options; builds on earlier runs must choose explicitly."""
    allowed = {"clinical": {"source_dir", "s3_prefix"}, "youtube": {"source_dir", "manifest", "s3_prefix"},
               **{dataset: {"s3_prefix"} for dataset in KINECAL_GROUPS},
               "gold": {"silver_runs", "previous_run", "fresh_split", "seed", "n_test"},
               "frontend": {"source_dir", "previous_run", "fresh_baselines"},
               "training": {"gold_run", "manifest", "seed", "train_sources", "selection_source",
                            "fit_assumed_normal", "model", "exercise", "baseline_run", "no_baseline", "gate_tolerance"}}
    defaults = {"n_test": GOLD_DEFAULTS.n_test_participants}
    used = {name for name in set().union(*allowed.values())
            if getattr(args, name) not in (None, False, defaults.get(name))}
    extra = used - allowed[args.dataset]
    if extra:
        parser.error(f"{args.dataset} does not take " + ", ".join("--" + name.replace("_", "-") for name in sorted(extra)))
    if args.s3_prefix and (args.source_dir or args.manifest):
        parser.error("--s3-prefix uses the files already in S3, including any annotation manifest")
    if args.dataset == "gold" and (not args.silver_runs or not (args.previous_run or args.fresh_split)):
        parser.error("gold needs --silver-runs and either --previous-run (keep split roles) or --fresh-split")
    if args.dataset == "frontend" and not (args.previous_run or args.fresh_baselines):
        parser.error("frontend needs --previous-run (keep baselines) or --fresh-baselines")
    if args.dataset == "training" and not args.gold_run:
        parser.error("training needs --gold-run")
    if args.dataset == "training":
        check_baseline_option(parser, args)


def check_baseline_option(parser, args):
    if bool(args.baseline_run) == bool(args.no_baseline):
        parser.error("training needs --baseline-run RUN_ID (gate against it) or --no-baseline (first model)")


def add_recipe_options(parser):
    """Training options; defaults come from form_analysis.training.DEFAULT_RECIPE (the app's model)."""
    parser.add_argument("--exercise", help="Training: exercise to train (default sit_to_stand, the only one supported)")
    parser.add_argument("--train-sources", nargs="+", metavar="DATASET",
                        help="Training: datasets to fit (default ui_prmd kinecal)")
    parser.add_argument("--selection-source", help="Training: dataset whose CV score selects the model (default ui_prmd)")
    parser.add_argument("--fit-assumed-normal", action=argparse.BooleanOptionalAction,
                        help="Training: fit KINECAL's assumed-normal reps as correct examples (default on)")
    parser.add_argument("--model", help="Training: logistic (default), boosted_trees, or auto (best CV score)")
    parser.add_argument("--baseline-run", metavar="RUN_ID", help="Training: accepted training run the gate compares with")
    parser.add_argument("--no-baseline", action="store_true", help="Training: first model, no gate comparison")
    parser.add_argument("--gate-tolerance", type=float, help="Training: allowed worsening per gate metric (default 0.05)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    upload = commands.add_parser("prepare")
    upload.add_argument("--environment", choices=("dev", "prod"), default="dev")
    upload.add_argument("dataset", choices=(*SILVER_DATASETS, *RUN_PREFIXES))
    upload.add_argument("--run-id", required=True)
    upload.add_argument("--request-file", type=Path, required=True)
    upload.add_argument("--source-dir", type=Path, help="Local dataset directory (defaults to the cached sample)")
    upload.add_argument("--s3-prefix", help="Reviewed source batch under datasets/ in the raw S3 bucket")
    upload.add_argument("--manifest", type=Path, help="YouTube annotation manifest (defaults to the curated sample)")
    upload.add_argument("--silver-runs", nargs="+", metavar="RUN_ID", help="Gold: accepted silver run IDs, one per dataset")
    split = upload.add_mutually_exclusive_group()
    split.add_argument("--previous-run", metavar="RUN_ID",
                       help="Gold: accepted gold run whose split roles are kept; "
                            "frontend: accepted frontend run whose complete baselines are kept")
    split.add_argument("--fresh-split", action="store_true", help="Gold: draw new split roles (first gold run only)")
    split.add_argument("--fresh-baselines", action="store_true", help="Frontend: build every baseline from these sessions")
    upload.add_argument("--seed", type=int, help=f"Gold: split seed (default {GOLD_DEFAULTS.split_seed}); "
                                                  "training: training seed (default 490)")
    upload.add_argument("--n-test", type=int, default=GOLD_DEFAULTS.n_test_participants, help="Gold: test participants per dataset")
    upload.add_argument("--gold-run", metavar="RUN_ID", help="Training: accepted gold run to train on")
    add_recipe_options(upload)
    chain = commands.add_parser("run", help="silver → gold → training; rerun the same command to resume")
    chain.add_argument("--environment", choices=("dev", "prod"), default="dev")
    chain.add_argument("--name", required=True, help="Run IDs become <name>-<dataset>, gold-<name>, train-<name>")
    chain.add_argument("--sources", nargs="+", default=[], choices=SILVER_DATASETS, help="Silver datasets to build")
    chain.add_argument("--silver-runs", nargs="+", default=[], metavar="RUN_ID",
                       help="Accepted silver runs to include without rebuilding")
    split = chain.add_mutually_exclusive_group(required=True)
    split.add_argument("--previous-gold", metavar="RUN_ID", help="Accepted gold run whose split roles are kept")
    split.add_argument("--fresh-split", action="store_true", help="Draw new split roles (first gold run only)")
    chain.add_argument("--seed", type=int, help="Training seed (default 490)")
    add_recipe_options(chain)
    launch = commands.add_parser("start")
    launch.add_argument("--environment", choices=("dev", "prod"), default="dev")
    launch.add_argument("--request-file", type=Path, required=True)
    launch.add_argument("--wait", action="store_true")
    inspect = commands.add_parser("status")
    inspect.add_argument("--environment", choices=("dev", "prod"), default="dev")
    inspect.add_argument("execution_arn")
    args = parser.parse_args(argv)
    if args.command == "prepare":
        check_prepare_options(parser, args)
    if args.command == "run":
        check_baseline_option(parser, args)
    with environment_storage(args.environment) as storage:
        if args.command == "run":
            from .chain import run_chain
            from .s3_runtime import refresh_credentials

            def clients(refresh=False):
                if refresh:
                    refresh_credentials(storage.region)
                return aws_client("s3"), aws_client("stepfunctions"), aws_client("logs")

            result = run_chain(clients, storage, name=args.name,
                               sources=args.sources, silver_runs=args.silver_runs, previous_gold=args.previous_gold,
                               recipe=training_recipe(args), exercise_id=args.exercise or "sit_to_stand",
                               baseline_run=args.baseline_run, gate_tolerance=args.gate_tolerance,
                               settings=lambda dataset: workflow_settings(dataset, args.environment))
            print(json.dumps(result, indent=2))
            return
        s3 = aws_client("s3") if args.command == "prepare" else None
        if args.command == "prepare" and args.dataset == "gold":
            seed = GOLD_DEFAULTS.split_seed if args.seed is None else args.seed
            request = prepare_gold(s3, storage, args.run_id, args.silver_runs, args.previous_run, seed, args.n_test)
        elif args.command == "prepare" and args.dataset == "frontend":
            previous = accepted_reference(s3, storage, args.previous_run, "frontend")
            request = prepare(s3, storage, "frontend", args.run_id, prepare_frontend_inputs(args.source_dir),
                              {"previous_frontend": previous})
        elif args.command == "prepare" and args.dataset == "training":
            request = prepare_training(s3, storage, args.run_id, args.gold_run, training_recipe(args),
                                       baseline_run_id=args.baseline_run, exercise_id=args.exercise or "sit_to_stand",
                                       youtube_manifest=args.manifest, gate_tolerance=args.gate_tolerance)
        elif args.command == "prepare" and args.s3_prefix:
            request = prepare_from_s3(s3, storage, args.dataset, args.run_id, args.s3_prefix)
        elif args.command == "prepare" and args.dataset in KINECAL_GROUPS:
            request = prepare_kinecal(s3, storage, args.dataset, args.run_id)
        elif args.command == "prepare":
            options = {"source": args.source_dir} if args.source_dir else {}
            if args.dataset == "youtube" and args.manifest:
                options["manifest_path"] = args.manifest
            files = {"clinical": prepare_clinical_inputs, "youtube": prepare_youtube_inputs}[args.dataset](**options)
            request = prepare(s3, storage, args.dataset, args.run_id, files)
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
            settings = workflow_settings(request.get("dataset"), args.environment)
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
