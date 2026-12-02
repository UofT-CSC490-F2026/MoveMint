"""Run accepted bronze exercise batches through cloud silver and measurement gold, then optionally train.

This does not use the sit-to-stand training chain. --extra-silver-runs adds other accepted
silver runs (e.g. REHAB24) to the gold run, under the gold run ID --gold-run-id names. --train
then trains the one named exercise's model on that gold run (exercise_model trainer, default
recipe), gated against --baseline. With --baseline, a new gold run carries the baseline's gold
split forward (previous run), so people the baseline trained on stay out of the test set. A saved report names every execution and accepted output;
reruns reuse accepted runs and running executions.
"""

import argparse
import json
from pathlib import Path
import time

from infra.scripts import run_monitor
from infra.scripts.run_monitor import RenewingClients
from infra.scripts.s3_runtime import environment_storage
from infra.scripts.workflow import prepare_from_s3, workflow_settings
from infra.worker.exercise_routes import EXERCISE_TRAINER, trained_by
from infra.worker.exercise_training import default_recipe
from infra.worker.run_requests import accepted_dataset, accepted_inputs, prepare_gold, prepare_training
from data_pipeline.shared.config import PROJECT_ROOT
from data_pipeline.shared.exercise_sources import EXERCISE_SOURCES

TRAINABLE = trained_by(EXERCISE_TRAINER)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--exercise", nargs="+", choices=tuple(EXERCISE_SOURCES), default=list(EXERCISE_SOURCES),
                        help="Exercises to run (default: all); gold then covers only these")
    parser.add_argument("--environment", choices=("dev", "prod"), default="dev")
    parser.add_argument("--report", type=Path, default=PROJECT_ROOT / "infra/.requests/exercise-runs.json")
    parser.add_argument("--extra-silver-runs", nargs="+", default=[], metavar="RUN_ID",
                        help="Accepted silver runs to add to the gold run (e.g. a REHAB24 run); needs --gold-run-id")
    parser.add_argument("--gold-run-id", help="Gold run ID (exercise-gold-...); default exercise-gold-<batch>[-<exercises>]")
    parser.add_argument("--train", metavar="RUN_ID", help="Also train the one --exercise on the gold run (train-...)")
    parser.add_argument("--baseline", metavar="RUN_ID",
                        help="Accepted training run of the same exercise to gate against (default: none, first model)")
    parser.add_argument("--no-synthetic", action="store_true", help="Train on real reps only")
    args = parser.parse_args(argv)
    check_options(parser, args)
    report = json.loads(args.report.read_text()) if args.report.exists() else {"batch": args.batch, "executions": {}, "accepted": {}}
    if report["batch"] != args.batch:
        raise ValueError("Report belongs to a different batch")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    def save():
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with environment_storage(args.environment) as storage:
        clients = RenewingClients(storage.region)
        def on_s3(function, *options, **keywords):  # renews expired credentials and retries
            return clients.call(lambda s3, sfn: function(s3, storage, *options, **keywords))
        def launch(dataset, run_id, request):
            return run_monitor.launch(clients, workflow_settings(dataset, args.environment), run_id, request)
        runs = {}
        for exercise in args.exercise:
            run_id = f"{args.batch}-{exercise}"
            runs[run_id] = exercise
            if on_s3(accepted_dataset, run_id) == exercise:
                continue
            request = on_s3(prepare_from_s3, exercise, run_id, f"datasets/{exercise}/{args.batch}")
            report["executions"][run_id] = launch(exercise, run_id, request)
            save()
        def accepted(run_id, record):
            report["accepted"][run_id] = record
            print(json.dumps({"run_id": run_id, "summary": record["summary"]}), flush=True)
            save()
        def wait_for(selected):
            waiting = {run_id: (dataset, report["executions"].get(run_id)) for run_id, dataset in selected.items()
                       if run_id not in report["accepted"]}
            run_monitor.wait_until_accepted(clients, storage, waiting, on_accepted=accepted, sleep=time.sleep)
        wait_for(runs)
        selected = sorted(set(args.exercise))
        gold_id = args.gold_run_id or (f"exercise-gold-{args.batch}" if selected == sorted(EXERCISE_SOURCES)
                                       else f"exercise-gold-{args.batch}-" + "-".join(selected))
        silver_runs = [*runs, *args.extra_silver_runs]
        previous = on_s3(baseline_gold, args.baseline) if args.baseline else None
        if previous == gold_id:
            previous = None  # training on the baseline's own gold run: the same split already
        if on_s3(accepted_dataset, gold_id) == "exercise_gold":
            on_s3(check_reused_gold, gold_id, silver_runs, previous)
        else:
            request = on_s3(prepare_gold, gold_id, silver_runs, previous, dataset="exercise_gold")
            report["executions"][gold_id] = launch("exercise_gold", gold_id, request)
            save()
        wait_for({gold_id: "exercise_gold"})
        if args.train:
            exercise = args.exercise[0]
            if on_s3(accepted_dataset, args.train) != "training":
                recipe = {**default_recipe(exercise), **({"synthetic_weight": None} if args.no_synthetic else {})}
                request = on_s3(prepare_training, args.train, gold_id, recipe,
                                baseline_run_id=args.baseline, exercise_id=exercise)
                report["executions"][args.train] = launch("training", args.train, request)
                save()
            wait_for({args.train: "training"})
            print(training_outcome(report["accepted"][args.train]), flush=True)
        report["raw_bucket"], report["cleaned_bucket"] = storage.raw_bucket, storage.cleaned_bucket
        save()


def check_options(parser, args):
    """Refuse option combinations before anything is uploaded or started."""
    if args.extra_silver_runs and not args.gold_run_id:
        parser.error("--extra-silver-runs needs --gold-run-id, so the default gold run (without them) is never reused")
    if args.gold_run_id and not args.gold_run_id.startswith("exercise-gold-"):
        parser.error("--gold-run-id must start with exercise-gold-")
    if (args.baseline or args.no_synthetic) and not args.train:
        parser.error("--baseline and --no-synthetic only apply with --train")
    if args.train:
        if len(set(args.exercise)) != 1 or args.exercise[0] not in TRAINABLE:
            parser.error(f"--train needs exactly one --exercise with a trainer: {', '.join(TRAINABLE)}")
        if not args.train.startswith("train-"):
            parser.error("--train must be a run ID that starts with train-")


def baseline_gold(s3, storage, baseline):
    """The gold run an accepted training run was trained on."""
    return accepted_inputs(s3, storage, baseline)["gold_run"]["run_id"]


def check_reused_gold(s3, storage, gold_id, silver_runs, previous):
    """An accepted gold run is reused only if it was built from exactly these silver runs and,
    with a baseline, from the baseline's split."""
    manifest = accepted_inputs(s3, storage, gold_id)
    built = sorted(reference["run_id"] for reference in manifest["silver_runs"])
    if built != sorted(silver_runs):
        raise ValueError(f"{gold_id} is accepted but was built from {', '.join(built)}, not "
                         f"{', '.join(sorted(silver_runs))}; use another --gold-run-id")
    built_previous = (manifest.get("previous_gold") or {}).get("run_id")
    if previous is not None and built_previous != previous:
        raise ValueError(f"{gold_id} is accepted but its split does not carry forward the baseline's gold run "
                         f"{previous}, so its test people may include people the baseline trained on; "
                         "use another --gold-run-id")


def training_outcome(record):
    """One line: registered or rejected, and the gate's reasons."""
    summary = record.get("summary", {})
    gate = summary.get("gate") or {}
    reasons = "; ".join(gate.get("reasons") or []) or "no reasons given"
    if summary.get("status") == "registered":
        return f"{record['request']['run_id']}: registered (gate passed: {reasons})"
    return f"{record['request']['run_id']}: REJECTED by the gate: {reasons}"


if __name__ == "__main__":
    main()
