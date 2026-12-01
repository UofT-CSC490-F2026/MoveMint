"""Prepare a complete input manifest, manually start a workflow, or inspect it.

Silver and frontend requests pin uploaded raw sources; gold requests pin accepted silver
SUCCESS.json records; training requests pin an accepted gold run, the YouTube annotation
manifest and a form-analysis-model recipe. Requests that build on an earlier run pin that
run's SUCCESS.json too.
"""

import argparse
import json
import re
from pathlib import Path
import tempfile
import time
from uuid import uuid4

from infra.worker.run_requests import (  # noqa: F401  (prepare_training_inputs is re-exported)
    GOLD_DEFAULTS, accepted_reference, copy_run_sources, pin_object, prepare, prepare_gold, prepare_training, promote,
    prepare_training_inputs, publish_source_request, seed, source_request,
)
from infra.worker.verify_pipeline_s3 import local_source_files
from infra.worker.workflow_worker import (
    KINECAL_GROUPS, RUN_PREFIXES, SILVER_DATASETS, aws_client, download_pinned, json_bytes,
    silver_source_files, validate_request, validate_source_path,
)
from data_pipeline.shared.config import PROJECT_ROOT, FrontendConfig
from data_pipeline.youtube import load_manifest
from data_pipeline.youtube_pose import DEFAULT_MANIFEST, DEFAULT_MODEL, validate_local_inputs
from .s3_runtime import command_json, environment_storage
from data_pipeline.shared.exercise_sources import EXERCISE_SOURCES
from infra.worker.exercise_routes import ROUTES


CLINICAL_DIRECTORY = PROJECT_ROOT / "data/sample-raw-data/UI-PRMD/Segmented"
YOUTUBE_DIRECTORY = PROJECT_ROOT / "data/sample-raw-data/youtube"
ARTIFACTS_DIRECTORY = PROJECT_ROOT / "form-analysis-model/artifacts"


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
    from infra.worker.frontend_worker import landed_files

    source = Path(source if source is not None else FrontendConfig.load().landing_uri)
    return {relative: source / relative for relative in sorted(landed_files(source))}


def training_recipe(args):
    """The request recipe: the app's default recipe, with any options the caller changed.
    Per-exercise models (the exercise_model trainer in exercise_routes) take only --seed,
    --synthetic-weight and --no-synthetic."""
    from infra.worker import exercise_training
    from infra.worker.exercise_routes import EXERCISE_TRAINER, route
    from infra.worker.training_worker import default_recipe

    if route(getattr(args, "exercise", None) or "sit_to_stand").trainer == EXERCISE_TRAINER:
        other = [name for name in ("train_sources", "selection_source", "fit_assumed_normal", "model", "feature_set")
                 if getattr(args, name, None) is not None]
        if other:
            raise ValueError(f"{args.exercise} training does not take " + ", ".join("--" + n.replace("_", "-") for n in other))
        recipe = exercise_training.default_recipe(args.exercise)
        for name in ("seed", "synthetic_weight"):
            if getattr(args, name, None) is not None:
                recipe[name] = getattr(args, name)
        if getattr(args, "no_synthetic", False):
            recipe["synthetic_weight"] = None
        return recipe
    recipe = default_recipe()
    for name in ("train_sources", "selection_source", "fit_assumed_normal", "model", "seed", "feature_set",
                 "synthetic_weight"):
        if getattr(args, name, None) is not None:
            recipe[name] = list(args.train_sources) if name == "train_sources" else getattr(args, name)
    if getattr(args, "no_synthetic", False):
        recipe["synthetic_weight"] = None
    return recipe


def prepare_kinecal(s3, storage, dataset, run_id):
    """Upload the register and inventory; the Fargate workers fetch the pinned frames."""
    from data_pipeline.kinecal import build_inventory, fetch_register

    register = fetch_register()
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
            if dataset == "rehab24":
                from data_pipeline.adapters.rehab24 import selected_video
                if path != "Segmentation.csv" and not selected_video(path):
                    continue
            manifest["files"].append({"path": path, **pin_object(s3, storage.raw_bucket, key)})
    if not manifest["files"]:
        raise ValueError("No source files under the S3 batch prefix")
    entries = {entry["path"]: entry for entry in manifest["files"]}
    if dataset == "clinical":
        # Correct reps end _positions.txt, incorrect ones _positions_inc.txt; each has a matching angles file.
        position = re.compile(r"Kinect/Positions/(m05_s\d+_e\d+)_positions(_inc)?\.txt")
        positions = {path for path in entries if position.fullmatch(path)}
        paired = {"Kinect/Angles/{}_angles{}.txt".format(*position.fullmatch(path).groups(""))
                  for path in positions}
        if not positions or set(entries) != positions | paired:
            raise ValueError("Clinical batch requires matching sit-to-stand position and angle files")
    else:
        with tempfile.TemporaryDirectory(prefix="movemint-batch-") as directory:
            root = Path(directory)
            if dataset == "rehab24":
                from data_pipeline.adapters.rehab24 import inventory
                annotation = entries.get("Segmentation.csv")
                if annotation is None:
                    raise ValueError("REHAB24 requires Segmentation.csv")
                download_pinned(s3, storage.raw_bucket, folder + "Segmentation.csv", annotation, root / "Segmentation.csv")
                expected = {"Segmentation.csv", *(source["path"] for source in inventory(root, entries))}
                if expected != set(entries):
                    raise ValueError("REHAB24 source set does not match annotations")
                return publish_source_request(s3, storage, request, manifest)
            if dataset == "youtube":
                for path, entry in entries.items():
                    if path == "manifest.json" or path.endswith(".info.json"):
                        download_pinned(s3, storage.raw_bucket, folder + path, entry, root / path)
            try:
                if dataset == "youtube":
                    from data_pipeline.adapters.youtube_pose import YouTubePoseMapper

                    YouTubePoseMapper(load_manifest(root / "manifest.json"), root, DEFAULT_MODEL)
                expected = silver_source_files(root, dataset)
            except FileNotFoundError as error:
                raise ValueError("S3 batch is missing a manifest or video sidecar") from error
            if expected != set(entries):
                raise ValueError("Manifest file set does not match the selected dataset")
    return publish_source_request(s3, storage, request, manifest)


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
    """Terraform settings of the state machine that runs this dataset's requests (or the chain)."""
    if dataset == "chain":
        return command_json("terraform", f"-chdir=infra/envs/{environment}", "output", "-json", "chain_workflow")
    if dataset in RUN_PREFIXES:
        workflows = command_json("terraform", f"-chdir=infra/envs/{environment}", "output", "-json", "pipeline_workflows")
        return workflows.get(dataset) or {}
    return command_json("terraform", f"-chdir=infra/envs/{environment}", "output", "-json", "workflow")


def check_prepare_options(parser, args):
    """Each dataset accepts only its own options; builds on earlier runs must choose explicitly."""
    allowed = {"clinical": {"source_dir", "s3_prefix"}, "youtube": {"source_dir", "manifest", "s3_prefix"},
               "rehab24": {"source_dir", "s3_prefix"},
               **{dataset: {"source_dir", "s3_prefix"} for dataset in EXERCISE_SOURCES},
               "exercise_gold": {"silver_runs", "previous_run", "fresh_split", "seed", "n_test"},
               **{dataset: {"s3_prefix"} for dataset in KINECAL_GROUPS},
               "gold": {"silver_runs", "previous_run", "fresh_split", "seed", "n_test", "synthetic", "manifest"},
               "frontend": {"source_dir", "previous_run", "fresh_baselines"},
               "training": {"gold_run", "manifest", "seed", "train_sources", "selection_source",
                            "fit_assumed_normal", "model", "exercise", "baseline_run", "no_baseline", "gate_tolerance",
                            "feature_set", "synthetic_weight", "no_synthetic"}}
    defaults = {"n_test": GOLD_DEFAULTS.n_test_participants}
    used = {name for name in set().union(*allowed.values())
            if getattr(args, name) not in (None, False, defaults.get(name))}
    extra = used - allowed[args.dataset]
    if extra:
        parser.error(f"{args.dataset} does not take " + ", ".join("--" + name.replace("_", "-") for name in sorted(extra)))
    if args.s3_prefix and (args.source_dir or args.manifest):
        parser.error("--s3-prefix uses the files already in S3, including any annotation manifest")
    if args.dataset in ("gold", "exercise_gold") and (not args.silver_runs or not (args.previous_run or args.fresh_split)):
        parser.error("gold needs --silver-runs and either --previous-run (keep split roles) or --fresh-split")
    if args.dataset == "gold" and args.manifest and not args.synthetic:
        parser.error("gold uses --manifest only with --synthetic")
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
    parser.add_argument("--exercise", choices=tuple(ROUTES), help="Training: exercise to train (default sit_to_stand; shoulder_abduction "
                                           "trains the per-exercise model on an exercise_gold --gold-run). "
                                           "The run chain is sit_to_stand only; use infra.scripts.exercise_run --train")
    parser.add_argument("--train-sources", nargs="+", metavar="DATASET",
                        help="Training: datasets to fit (default ui_prmd kinecal)")
    parser.add_argument("--selection-source", help="Training: dataset whose CV score selects the model (default ui_prmd)")
    parser.add_argument("--fit-assumed-normal", action=argparse.BooleanOptionalAction,
                        help="Training: fit KINECAL's assumed-normal reps as correct examples (default on)")
    parser.add_argument("--model", help="Training: logistic (default), boosted_trees, or auto (best CV score)")
    parser.add_argument("--feature-set", choices=("form", "form_stance_arm", "movement"),
                        help="Training: model inputs (default form_stance_arm; all but form need the gold sidecar)")
    synthetic = parser.add_mutually_exclusive_group()
    synthetic.add_argument("--synthetic-weight", type=float,
                           help="Training: share of the incorrect class's weight for the gold run's synthetic faults (default 0.3)")
    synthetic.add_argument("--no-synthetic", action="store_true", help="Training: fit real reps only")
    parser.add_argument("--baseline-run", metavar="RUN_ID", help="Training: accepted training run the gate compares with")
    parser.add_argument("--no-baseline", action="store_true", help="Training: first model, no gate comparison")
    parser.add_argument("--gate-tolerance", type=float, help="Training: allowed worsening per gate metric (default 0.05)")


def build_parser():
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
    upload.add_argument("--synthetic", action="store_true",
                        help="Gold: also make kinecal-v4's synthetic faults from train-pool reps (pins --manifest)")
    upload.add_argument("--gold-run", metavar="RUN_ID", help="Training: accepted gold run to train on")
    add_recipe_options(upload)
    chain = commands.add_parser("run", help="silver → gold → training in the cloud chain; rerun to resume")
    chain.add_argument("--environment", choices=("dev", "prod"), default="dev")
    chain.add_argument("--name", required=True, help="Run IDs become <name>-<dataset>, gold-<name>, train-<name>")
    chain.add_argument("--sources", nargs="+", default=[], choices=SILVER_DATASETS, help="Silver datasets to build")
    chain.add_argument("--silver-runs", nargs="+", default=[], metavar="RUN_ID",
                       help="Accepted silver runs to include without rebuilding")
    split = chain.add_mutually_exclusive_group(required=True)
    split.add_argument("--previous-gold", metavar="RUN_ID", help="Accepted gold run whose split roles are kept")
    split.add_argument("--fresh-split", action="store_true", help="Draw new split roles (first gold run only)")
    chain.add_argument("--seed", type=int, help="Training seed (default 490)")
    chain.add_argument("--no-wait", action="store_true", help="Return once the cloud chain has started")
    chain.add_argument("--s3-sources", nargs="+", default=[], metavar="DATASET=PREFIX",
                       help="Build these sources from a batch already in S3, e.g. clinical=datasets/ui_prmd/v1")
    add_recipe_options(chain)
    copy = commands.add_parser("seed", help="Copy a source set once into raw/datasets/ (UI-PRMD, YouTube)")
    copy.add_argument("--environment", choices=("dev", "prod"), default="dev")
    copy.add_argument("dataset", choices=("clinical", "youtube"))
    copy.add_argument("--s3-prefix", required=True, help="Destination under datasets/, e.g. datasets/ui_prmd/v1")
    source = copy.add_mutually_exclusive_group()
    source.add_argument("--source-dir", type=Path, help="Local dataset directory (defaults to the cached sample)")
    source.add_argument("--from-run", metavar="RUN_ID",
                        help="Copy an accepted silver run's pinned sources inside S3 instead of uploading local files")
    copy.add_argument("--manifest", type=Path, help="YouTube annotation manifest (defaults to the curated sample)")
    publish = commands.add_parser("promote", help="Copy a registered training run into form-analysis-model/artifacts/")
    publish.add_argument("--environment", choices=("dev", "prod"), default="dev")
    publish.add_argument("run_id", help="Accepted training run whose gate passed (registered)")
    publish.add_argument("--name", required=True, help="Folder under form-analysis-model/artifacts/ (must not exist)")
    launch = commands.add_parser("start")
    launch.add_argument("--environment", choices=("dev", "prod"), default="dev")
    launch.add_argument("--request-file", type=Path, required=True)
    launch.add_argument("--wait", action="store_true")
    inspect = commands.add_parser("status")
    inspect.add_argument("--environment", choices=("dev", "prod"), default="dev")
    inspect.add_argument("execution_arn")
    return parser


def prepare_request(s3, storage, args):
    """The run request for `prepare <dataset>`, after uploading and pinning its inputs."""
    if args.dataset == "exercise_gold":
        return prepare_gold(s3, storage, args.run_id, args.silver_runs, previous_run=args.previous_run,
                            split_seed=GOLD_DEFAULTS.split_seed if args.seed is None else args.seed,
                              n_test=args.n_test,
                            dataset="exercise_gold")
    if args.dataset == "gold":
        seed = GOLD_DEFAULTS.split_seed if args.seed is None else args.seed
        from data_pipeline.synthetic import TRAIN_POOL_DEFAULTS

        return prepare_gold(s3, storage, args.run_id, args.silver_runs, args.previous_run, seed, args.n_test,
                            synthetic=TRAIN_POOL_DEFAULTS if args.synthetic else None, youtube_manifest=args.manifest)
    if args.dataset == "frontend":
        previous = accepted_reference(s3, storage, args.previous_run, "frontend")
        return prepare(s3, storage, "frontend", args.run_id, prepare_frontend_inputs(args.source_dir),
                       {"previous_frontend": previous})
    if args.dataset == "training":
        return prepare_training(s3, storage, args.run_id, args.gold_run, training_recipe(args),
                                baseline_run_id=args.baseline_run, exercise_id=args.exercise or "sit_to_stand",
                                youtube_manifest=args.manifest, gate_tolerance=args.gate_tolerance)
    if args.s3_prefix:
        return prepare_from_s3(s3, storage, args.dataset, args.run_id, args.s3_prefix)
    if args.dataset == "rehab24":
        if args.source_dir:
            from data_pipeline.rehab24 import source_files
            return prepare(s3, storage, "rehab24", args.run_id,
                           {name: args.source_dir / name for name in source_files(args.source_dir)})
        return prepare_from_s3(s3, storage, "rehab24", args.run_id, "datasets/REHAB24/v1")
    if args.dataset in EXERCISE_SOURCES:
        if not args.source_dir:
            raise ValueError("New exercises require --source-dir with source.zip/source.json, or --s3-prefix")
        return prepare(s3, storage, args.dataset, args.run_id,
                       {name: args.source_dir / name for name in ("source.zip", "source.json")})
    if args.dataset in KINECAL_GROUPS:
        return prepare_kinecal(s3, storage, args.dataset, args.run_id)
    return prepare(s3, storage, args.dataset, args.run_id, local_inputs(args))


# Where each seeded source set comes from, recorded in its <prefix>.seed.json.
SEED_SOURCES = {
    "clinical": {"source": "UI-PRMD, segmented Kinect positions and angles, sit-to-stand (m05) only",
                 "source_url": "https://pmc.ncbi.nlm.nih.gov/articles/PMC5773117",
                 "citation": "Vakanski A, Jun H, Paul D, Baker R. A Data Set of Human Body Movements for Physical "
                             "Rehabilitation Exercises. Data. 2018;3(1):2."},
    "youtube": {"source": "YouTube videos and sidecars named in the reviewed annotation manifest",
                "source_url": None, "citation": None},
}


def seed_provenance(dataset, files):
    """Source, citation and the git commit of a tracked local copy (uncommitted changes are refused).

    Untracked copies, such as downloaded YouTube media, record no commit. YouTube seeds also list
    each video's URL from the manifest being seeded.
    """
    import subprocess

    def git(*args):
        return subprocess.run(["git", *args], cwd=PROJECT_ROOT, check=True, capture_output=True, text=True).stdout

    paths = [str(path) for path in files.values()]
    inside = all(Path(path).resolve().is_relative_to(PROJECT_ROOT) for path in paths)
    tracked = inside and len([path for path in git("ls-files", "-z", "--", *paths).split("\0") if path]) == len(paths)
    commit = None
    if tracked:
        if git("status", "--porcelain", "--", *paths).strip():
            raise ValueError("The local source copy has uncommitted changes; commit them before seeding")
        commit = git("log", "-1", "--format=%H", "--", *paths).strip() or None
    record = {"dataset": dataset, **SEED_SOURCES[dataset], "git_commit": commit,
              "copied_from": "repository" if tracked else "local files not tracked in git"}
    if dataset == "youtube":
        record["videos"] = [{"video_id": source["video_id"], "url": source["url"]}
                            for source in load_manifest(files["manifest.json"])["sources"]]
    return record


def local_inputs(args):
    """Local UI-PRMD or YouTube source files to upload, checked first."""
    options = {"source": args.source_dir} if args.source_dir else {}
    if args.dataset == "youtube" and args.manifest:
        options["manifest_path"] = args.manifest
    return {"clinical": prepare_clinical_inputs, "youtube": prepare_youtube_inputs}[args.dataset](**options)


def parse_s3_sources(parser, args):
    """{dataset: prefix} from --s3-sources DATASET=PREFIX; each must also be in --sources."""
    sources = {}
    for item in args.s3_sources:
        dataset, _, prefix = item.partition("=")
        if dataset not in args.sources or not prefix.startswith("datasets/"):
            parser.error(f"--s3-sources {item}: use DATASET=datasets/... for a dataset listed in --sources")
        sources[dataset] = prefix
    return sources


def run_command(storage, args, s3_sources):
    from .chain import run_chain
    from .s3_runtime import refresh_credentials

    def clients(refresh=False):
        if refresh:
            refresh_credentials(storage.region)
        return aws_client("s3"), aws_client("stepfunctions"), aws_client("logs")

    return run_chain(clients, storage, name=args.name, sources=args.sources, s3_sources=s3_sources,
                     silver_runs=args.silver_runs, previous_gold=args.previous_gold, recipe=training_recipe(args),
                     exercise_id=args.exercise or "sit_to_stand", baseline_run=args.baseline_run,
                     gate_tolerance=args.gate_tolerance, block=not args.no_wait,
                     settings=lambda dataset: workflow_settings(dataset, args.environment))


def start_command(client, args):
    """Start the request in --request-file; with --wait, poll until it finishes."""
    request = json.loads(args.request_file.read_text(encoding="utf-8"))
    arn = start(client, workflow_settings(request.get("dataset"), args.environment), request)
    print(f"Execution: {arn}", flush=True)
    result = status(client, arn)
    while args.wait and result["status"] == "RUNNING":
        time.sleep(5)
        result = status(client, arn)
    return result


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "prepare":
        check_prepare_options(parser, args)
    if args.command == "run":
        check_baseline_option(parser, args)
        s3_sources = parse_s3_sources(parser, args)
    with environment_storage(args.environment) as storage:
        if args.command == "run":
            print(json.dumps(run_command(storage, args, s3_sources), indent=2))
            return
        if args.command == "seed":
            if args.from_run:
                provenance = {**SEED_SOURCES[args.dataset], "git_commit": None}
                record = copy_run_sources(aws_client("s3"), storage, args.from_run, args.s3_prefix, provenance,
                                          args.dataset)
                origin = f"copied in S3 from {args.from_run}"
            else:
                files = local_inputs(args)
                record = seed(aws_client("s3"), storage, args.s3_prefix, files, seed_provenance(args.dataset, files))
                origin = f"git {record['git_commit']}"
            print(f"Seeded {len(record['files'])} files under s3://{storage.raw_bucket}/{record['prefix']} "
                  f"({origin}); provenance in {record['prefix']}.seed.json")
            return
        if args.command == "promote":
            destination = ARTIFACTS_DIRECTORY / args.name
            record = promote(aws_client("s3"), storage, args.run_id, destination)
            print(f"Promoted {args.run_id} ({record['selected_model']}) to {destination.relative_to(PROJECT_ROOT)}; "
                  "commit that folder to ship it")
            return
        if args.command == "prepare":
            request = prepare_request(aws_client("s3"), storage, args)
            path = args.request_file if args.request_file.is_absolute() else PROJECT_ROOT / args.request_file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(request, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(request, indent=2))
            return
        client = aws_client("stepfunctions")
        result = status(client, args.execution_arn) if args.command == "status" else start_command(client, args)
        print(json.dumps(result, indent=2))
        if result["status"] not in ("RUNNING", "SUCCEEDED"):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
