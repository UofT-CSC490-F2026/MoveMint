"""Train form-analysis-model on an accepted gold run and gate it.

Two trainers: form_analysis (the app's sit-to-stand model, on sit-to-stand gold) and
exercise_model (per-exercise models such as shoulder abduction, on exercise gold; see
exercise_training). Verify retrains from the same pinned inputs; outputs must match byte
for byte, except the report's created_at and staging paths. The gate compares held-out test
metrics with a frozen baseline (an accepted training run of the same trainer and exercise);
a failed gate still succeeds, recorded as rejected.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile

from data_pipeline.shared.config import PROJECT_ROOT
from . import exercise_training as exercise
from .workflow_worker import (
    OUTPUT_FILES, check_identity, check_outputs, check_reference, download_pinned, get_json, load_request_manifest,
    object_info, output_uri, put_json, read_success, split_uri, staged_sources, upload,
)


TRAINER = "form_analysis"
# Exercises the trainer supports; its gold loader refuses any other.
EXERCISES = ("sit_to_stand",)
# Every set but form needs the gold run's movement sidecar.
FEATURE_SETS = ("form", "form_stance_arm", "movement")
GOLD_TABLES = ("rep_features", "participant_splits")
SOURCE_FILES = {"youtube_manifest.json"}
RECIPE_KEYS = {"train_sources", "selection_source", "fit_assumed_normal", "model", "feature_set", "seed",
               "synthetic_weight"}
# Report fields that depend on when and where training ran, not on its inputs.
VOLATILE_REPORT_FIELDS = ("created_at", "gold_run")
SYNTHETIC_FILE = "synthetic_train_pool.parquet"
# Held-out test metrics, per source, the candidate may not worsen by more than the tolerance.
GATE_METRICS = {"false_alarm_rate": "lower", "incorrect_detection_rate": "higher", "assumed_normal_flag_rate": "lower"}
DEFAULT_GATE_TOLERANCE = 0.05
EXERCISE_OUTPUTS = {"model", "report", "report_md", "test", "example_input", "cv"}


def gate(candidate, baseline, tolerance):
    """{passed, reasons, checks}: every gate metric the baseline measured, on every source it tested."""
    if baseline is None:
        return {"passed": True, "reasons": ["no baseline: first model"], "checks": []}
    checks, reasons = [], []
    for source in sorted(baseline.get("test", {})):
        for metric, better in GATE_METRICS.items():
            ours = (candidate.get("test", {}).get(source) or {}).get(metric)
            theirs = baseline["test"][source].get(metric)
            if theirs is None:
                continue  # the baseline has no such measurement, so there is nothing to keep
            if ours is None:
                ok = False
            else:
                ok = ours <= theirs + tolerance if better == "lower" else ours >= theirs - tolerance
            checks.append({"source": source, "metric": metric, "candidate": ours, "baseline": theirs, "passed": ok})
            if not ok:
                reasons.append(f"{source} {metric} {ours} vs baseline {theirs} (tolerance {tolerance})")
    if not checks:
        reasons.append("the baseline has no held-out metrics to compare with")
    return {"passed": not reasons, "reasons": reasons, "checks": checks}


def form_analysis(module):
    """Import form_analysis.<module>; the package lives in form-analysis-model/, outside data_pipeline/."""
    root = str(PROJECT_ROOT / "form-analysis-model")
    if root not in sys.path:
        sys.path.insert(0, root)
    return importlib.import_module(f"form_analysis.{module}")


def default_recipe():
    """The app's default recipe (form_analysis.training.DEFAULT_RECIPE, kinecal-v4) in request form.
    Its synthetic faults are the gold run's synthetic_train_pool, so only the weight is a recipe field."""
    recipe = form_analysis("training").DEFAULT_RECIPE
    return {"train_sources": list(recipe["train_sources"]), "selection_source": recipe["selection_source"],
            "fit_assumed_normal": recipe["fit_assumed_normal"], "model": recipe["model_name"],
            "feature_set": recipe["feature_set"], "seed": recipe["seed"],
            "synthetic_weight": recipe["synthetic_weight"] if recipe.get("synthetic_path") else None}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def is_exercise(manifest):
    return manifest.get("trainer") == exercise.TRAINER


def validate_training_request(manifest):
    """Check the trainer, exercise, recipe, baseline and gate tolerance of a training manifest."""
    if is_exercise(manifest):
        exercise.validate(manifest)
    else:
        validate_sit_to_stand(manifest)
    if "baseline_run" not in manifest:
        raise ValueError("baseline_run must be an accepted training run or explicitly null (first model)")
    tolerance = manifest.get("gate_tolerance")
    if type(tolerance) not in (int, float) or not 0 <= tolerance <= 1:
        raise ValueError("gate_tolerance must be a number from 0 to 1")
    return manifest


def validate_sit_to_stand(manifest):
    if manifest.get("trainer") != TRAINER:
        raise ValueError(f"Training requests must name the {TRAINER} trainer (or {exercise.TRAINER})")
    if manifest.get("exercise_id") not in EXERCISES:
        raise ValueError(f"exercise_id must be one of {EXERCISES}")
    recipe = manifest.get("recipe")
    if not isinstance(recipe, dict) or set(recipe) != RECIPE_KEYS:
        raise ValueError(f"The recipe must have exactly these fields: {sorted(RECIPE_KEYS)}")
    sources = recipe["train_sources"]
    if (not isinstance(sources, list) or not sources or len(set(sources)) != len(sources)
            or not all(isinstance(source, str) and source for source in sources)):
        raise ValueError("train_sources must be a nonempty list of distinct dataset names")
    if not isinstance(recipe["selection_source"], str) or not recipe["selection_source"]:
        raise ValueError("selection_source must name a dataset")
    if type(recipe["fit_assumed_normal"]) is not bool:
        raise ValueError("fit_assumed_normal must be true or false")
    if recipe["model"] not in (*form_analysis("estimators").MODEL_NAMES, "auto"):
        raise ValueError("model must be a form-analysis estimator or auto")
    if recipe["feature_set"] not in FEATURE_SETS:
        raise ValueError(f"feature_set must be one of {FEATURE_SETS}")
    if type(recipe["seed"]) is not int or recipe["seed"] < 0:
        raise ValueError("seed must be an integer >= 0")
    weight = recipe["synthetic_weight"]
    if weight is not None and (type(weight) not in (int, float) or not 0 < weight < 1):
        raise ValueError("synthetic_weight must be null (real reps only) or strictly between 0 and 1")


def load_manifest(s3, request, raw_bucket, cleaned_bucket):
    if request["dataset"] != "training":
        raise ValueError("Expected a training request")
    manifest = load_request_manifest(s3, request, raw_bucket)
    check_reference(manifest.get("gold_run"), cleaned_bucket)
    validate_training_request(manifest)
    if manifest["baseline_run"] is not None:
        check_reference(manifest["baseline_run"], cleaned_bucket)
    return manifest


def gold_tables(recipe):
    """The gold outputs this recipe trains on."""
    tables = list(GOLD_TABLES)
    if recipe["feature_set"] != "form":
        tables.append("movement_features")
    if recipe["synthetic_weight"] is not None:
        tables.append("synthetic_train_pool")
    return tables


@contextmanager
def staged_inputs(s3, manifest, cleaned_bucket):
    """Work directory holding gold/<gold_run_id>/ and the pinned manifest. Yields (work, gold_run_id)."""
    if is_exercise(manifest):
        with exercise.staged_inputs(s3, manifest, cleaned_bucket) as staged:
            yield staged
        return
    with staged_sources(s3, manifest, lambda root: SOURCE_FILES) as root, \
            tempfile.TemporaryDirectory(prefix="movemint-training-") as directory:
        work = Path(directory)
        record = read_success(s3, manifest["gold_run"], cleaned_bucket)
        if record["request"]["dataset"] != "gold":
            raise ValueError("gold_run must be an accepted gold run")
        gold_run_id = record["summary"]["gold_run_id"]
        for name in gold_tables(manifest["recipe"]):
            entry = record["outputs"].get(name)
            if entry is None:
                raise ValueError(f"The recipe needs the gold run's {name}, which "
                                 f"{manifest['gold_run']['run_id']} does not have; build a new gold run")
            path = work / SYNTHETIC_FILE if name == "synthetic_train_pool" else work / "gold" / gold_run_id / f"{name}.parquet"
            download_pinned(s3, *split_uri(entry["uri"]), entry, path)
        (work / "youtube_manifest.json").write_bytes((root / "youtube_manifest.json").read_bytes())
        if manifest["baseline_run"] is not None:
            baseline = read_success(s3, manifest["baseline_run"], cleaned_bucket)
            if baseline["request"]["dataset"] != "training":
                raise ValueError("baseline_run must be an accepted training run")
            entry = baseline["outputs"]["report"]
            download_pinned(s3, *split_uri(entry["uri"]), entry, work / "baseline_report.json")
        yield work, gold_run_id


def baseline_report(work):
    path = work / "baseline_report.json"
    return read_json(path) if path.is_file() else None


def train(work, gold_run_id, manifest, output):
    """Run the trainer into output; return {output name: path} for every file it wrote."""
    _, names = OUTPUT_FILES["training"]
    if is_exercise(manifest):
        exercise.train(work, gold_run_id, manifest, output)
        files = {name: output / filename for name, filename in names.items() if (output / filename).is_file()}
        if {path.name for path in output.iterdir()} != {path.name for path in files.values()} \
                or set(files) != EXERCISE_OUTPUTS:
            raise ValueError(f"The exercise trainer must write exactly {sorted(EXERCISE_OUTPUTS)}")
        return files
    recipe = manifest["recipe"]
    form_analysis("training").train(
        work / "gold" / gold_run_id, output, seed=recipe["seed"], train_sources=tuple(recipe["train_sources"]),
        selection_source=recipe["selection_source"], manifest=work / "youtube_manifest.json",
        fit_assumed_normal=recipe["fit_assumed_normal"],
        model_name=None if recipe["model"] == "auto" else recipe["model"], feature_set=recipe["feature_set"],
        synthetic_path=None if recipe["synthetic_weight"] is None else work / SYNTHETIC_FILE,
        synthetic_weight=recipe["synthetic_weight"])
    files = {name: output / filename for name, filename in names.items() if (output / filename).is_file()}
    unexpected = {path.name for path in output.iterdir()} - {path.name for path in files.values()}
    if unexpected:
        raise ValueError(f"The trainer wrote files the workflow does not publish: {sorted(unexpected)}")
    tried = form_analysis("estimators").MODEL_NAMES if recipe["model"] == "auto" else (recipe["model"],)
    if {name for name in files if name.startswith("cv_")} != {f"cv_{model}" for model in tried}:
        raise ValueError("Cross-validation tables do not match the estimators the recipe trains")
    return files


def receipt_inputs(manifest):
    return {name: manifest[name] for name in
            ("gold_run", "files", "trainer", "exercise_id", "recipe", "baseline_run", "gate_tolerance")}


def process(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    generated_at = datetime.now(timezone.utc)
    with staged_inputs(s3, manifest, bucket) as (work, gold_run_id):
        paths = train(work, gold_run_id, manifest, work / "model")
        result = run_gate(manifest, read_json(paths["report"]), baseline_report(work), work, gold_run_id, paths.get("model"))
        for name, path in paths.items():
            upload(s3, *split_uri(output_uri(output, "training", name)), path)
    outputs = {name: object_info(s3, output_uri(output, "training", name)) for name in paths}
    receipt = {"request": request, "attempt_id": attempt_id, "outputs": outputs,
               "image": os.environ.get("WORKFLOW_IMAGE", "local"), "inputs": receipt_inputs(manifest),
               "gold_run_id": gold_run_id, "gate": result, "generated_at": generated_at.isoformat()}
    put_json(s3, bucket, prefix + "/processed.json", receipt)


def run_gate(manifest, report, baseline, work, gold_run_id, model_path):
    """Sit-to-stand compares the two reports. An exercise model and its baseline are both scored on
    the candidate's test people the baseline never trained on, since each report's rates come from
    its own gold split."""
    if not is_exercise(manifest):
        return gate(report, baseline, manifest["gate_tolerance"])
    if baseline is None:
        return gate(exercise.gate_view(report), None, manifest["gate_tolerance"])
    scope = "candidate_test_people_unseen_by_baseline"
    try:
        candidate, rescored, people = exercise.same_people_views(work, gold_run_id, manifest, model_path)
    except (ValueError, KeyError) as error:
        return {"passed": False, "reasons": [f"the models could not be compared on the same people: {error}"],
                "checks": [], "scored_on": scope, "scored_people": []}
    return {**gate(candidate, rescored, manifest["gate_tolerance"]), "scored_on": scope, "scored_people": people}


def stable_report(path):
    report = {key: value for key, value in read_json(path).items() if key not in VOLATILE_REPORT_FIELDS}
    if report.get("synthetic_training"):
        report["synthetic_training"] = {key: value for key, value in report["synthetic_training"].items()
                                        if key != "path"}  # the staged copy's temporary path
    return report


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_training(work, gold_run_id, accepted, recomputed, manifest):
    """The accepted outputs equal a retrain on the same inputs, and the saved model works."""
    if set(accepted) != set(recomputed):
        raise ValueError("A retrain on the pinned inputs writes a different set of outputs")
    stable = exercise.stable_report if is_exercise(manifest) else lambda report: report
    for name, path in accepted.items():
        if name == "report":
            if stable(stable_report(path)) != stable(stable_report(recomputed[name])):
                raise ValueError("report differs from a retrain on the pinned inputs")
        elif path.read_bytes() != recomputed[name].read_bytes():
            raise ValueError(f"{name} differs from a retrain on the pinned inputs")
    report = read_json(accepted["report"])
    if is_exercise(manifest):
        synthetic = recomputed["report"].parent.parent / f"{recomputed['report'].parent.name}-{exercise.SYNTHETIC_FILE}"
        exercise.check_report(work, gold_run_id, report, synthetic, manifest)
        return report, exercise.check_model(accepted["model"], accepted["example_input"])
    recipe = manifest["recipe"]
    gold = work / "gold" / gold_run_id
    tables = [name for name in gold_tables(recipe) if name != "synthetic_train_pool"]
    if ({name: report["input_sha256"].get(f"{name}.parquet") for name in tables}
            != {name: sha256(gold / f"{name}.parquet") for name in tables}
            or report["manifest_sha256"] != sha256(work / "youtube_manifest.json")):
        raise ValueError("The report does not name the pinned gold tables and manifest")
    synthetic = report.get("synthetic_training")
    if recipe["synthetic_weight"] is None:
        if synthetic is not None:
            raise ValueError("The report fitted synthetic faults the recipe did not ask for")
    elif (synthetic is None or synthetic.get("sha256") != sha256(work / SYNTHETIC_FILE)
            or synthetic.get("synthetic_weight") != recipe["synthetic_weight"]):
        raise ValueError("The report does not name the gold run's synthetic faults and weight")
    if (report["train_sources"] != recipe["train_sources"] or report["seed"] != recipe["seed"]
            or report["fit_assumed_normal"] != recipe["fit_assumed_normal"]
            or report["feature_set"] != recipe["feature_set"]
            or (recipe["model"] != "auto" and report["selected_model"] != recipe["model"])):
        raise ValueError("The report does not match the requested recipe")
    model = form_analysis("artifacts").load_model(accepted["model"])
    example = read_json(accepted["example_input"])
    assessment = model.predict(example["rep"], example["calibration"])
    if assessment.get("status") != "assessed":
        raise ValueError("The saved model does not assess its own example input")
    return report, assessment


def verify(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    receipt, _ = get_json(s3, bucket, prefix + "/processed.json")
    check_identity(receipt, request, attempt_id)
    check_outputs(receipt, request, output)
    if receipt.get("inputs") != receipt_inputs(manifest):
        raise ValueError("Processed inputs do not match the request manifest")
    for entry in receipt["outputs"].values():
        if object_info(s3, entry["uri"]) != entry:
            raise ValueError("Processed output changed before verification")
    _, files = OUTPUT_FILES["training"]
    with staged_inputs(s3, manifest, bucket) as (work, gold_run_id):
        if gold_run_id != receipt.get("gold_run_id"):
            raise ValueError("The receipt names a different gold run")
        accepted = {name: download_pinned(s3, *split_uri(entry["uri"]), entry, work / "accepted" / files[name])
                    for name, entry in receipt["outputs"].items()}
        recomputed = train(work, gold_run_id, manifest, work / "recheck")
        report, assessment = check_training(work, gold_run_id, accepted, recomputed, manifest)
        result = run_gate(manifest, report, baseline_report(work), work, gold_run_id, accepted.get("model"))
        if result != receipt.get("gate"):
            raise ValueError("The recorded gate differs from a recomputation")
    baseline = manifest["baseline_run"]
    summary = {"status": "registered" if result["passed"] else "rejected", "gate": result,
               "baseline_run": baseline["run_id"] if baseline else None, "gold_run_id": gold_run_id}
    if is_exercise(manifest):
        summary.update(exercise.summary(report, assessment))
    else:
        summary.update({"exercise_id": manifest["exercise_id"], "trainer": TRAINER,
                        "selected_model": report["selected_model"], "train_sources": report["train_sources"],
                        "feature_set": report["feature_set"], "model_input_version": report["model_input_version"],
                        "counts": report["counts"], "scikit_learn": report["versions"]["scikit-learn"],
                        "example_probability_correct": assessment.get("probability_correct")})
    report_doc = {**receipt, "verified": True, "summary": summary,
                  "verified_at": datetime.now(timezone.utc).isoformat()}
    put_json(s3, bucket, prefix + "/verified.json", report_doc)
