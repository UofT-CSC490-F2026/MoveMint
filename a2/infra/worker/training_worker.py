"""Train form-analysis-model (the app's model) on an accepted gold run.

Verify retrains from the same pinned inputs; outputs must match byte for byte, except the
report's created_at and staging path.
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

from a2.pipelines.shared.config import PROJECT_ROOT
from .workflow_worker import (
    OUTPUT_FILES, check_identity, check_outputs, check_reference, download_pinned, get_json, load_request_manifest,
    object_info, output_uri, put_json, read_success, split_uri, staged_sources, upload,
)


TRAINER = "form_analysis"
# Exercises the trainer supports; its gold loader refuses any other.
EXERCISES = ("sit_to_stand",)
# Cloud gold has no movement sidecar, so only the 5 form features can be trained here.
FEATURE_SETS = ("form",)
GOLD_TABLES = ("rep_features", "participant_splits")
SOURCE_FILES = {"youtube_manifest.json"}
RECIPE_KEYS = {"train_sources", "selection_source", "fit_assumed_normal", "model", "feature_set", "seed"}
# Report fields that depend on when and where training ran, not on its inputs.
VOLATILE_REPORT_FIELDS = ("created_at", "gold_run")


def form_analysis(module):
    """Import form_analysis.<module>; the package lives in form-analysis-model/, outside a2/."""
    root = str(PROJECT_ROOT / "form-analysis-model")
    if root not in sys.path:
        sys.path.insert(0, root)
    return importlib.import_module(f"form_analysis.{module}")


def default_recipe():
    """The app's default model recipe (form_analysis.training.DEFAULT_RECIPE) in request form."""
    recipe = form_analysis("training").DEFAULT_RECIPE
    return {"train_sources": list(recipe["train_sources"]), "selection_source": "ui_prmd",
            "fit_assumed_normal": recipe["fit_assumed_normal"], "model": recipe["model_name"],
            "feature_set": recipe["feature_set"], "seed": 490}


def validate_recipe(manifest):
    if manifest.get("trainer") != TRAINER:
        raise ValueError(f"Training requests must name the {TRAINER} trainer")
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
    return manifest


def load_manifest(s3, request, raw_bucket, cleaned_bucket):
    if request["dataset"] != "training":
        raise ValueError("Expected a training request")
    manifest = load_request_manifest(s3, request, raw_bucket)
    check_reference(manifest.get("gold_run"), cleaned_bucket)
    return validate_recipe(manifest)


@contextmanager
def staged_inputs(s3, manifest, cleaned_bucket):
    """Work directory holding gold/<gold_run_id>/ and the pinned manifest. Yields (work, gold_run_id)."""
    with staged_sources(s3, manifest, lambda root: SOURCE_FILES) as root, \
            tempfile.TemporaryDirectory(prefix="movemint-training-") as directory:
        work = Path(directory)
        record = read_success(s3, manifest["gold_run"], cleaned_bucket)
        if record["request"]["dataset"] != "gold":
            raise ValueError("gold_run must be an accepted gold run")
        gold_run_id = record["summary"]["gold_run_id"]
        for name in GOLD_TABLES:
            entry = record["outputs"][name]
            download_pinned(s3, *split_uri(entry["uri"]), entry, work / "gold" / gold_run_id / f"{name}.parquet")
        (work / "youtube_manifest.json").write_bytes((root / "youtube_manifest.json").read_bytes())
        yield work, gold_run_id


def train(work, gold_run_id, manifest, output):
    """Run the form-analysis trainer into output; return {output name: path} for every file it wrote."""
    recipe = manifest["recipe"]
    form_analysis("training").train(
        work / "gold" / gold_run_id, output, seed=recipe["seed"], train_sources=tuple(recipe["train_sources"]),
        selection_source=recipe["selection_source"], manifest=work / "youtube_manifest.json",
        fit_assumed_normal=recipe["fit_assumed_normal"],
        model_name=None if recipe["model"] == "auto" else recipe["model"], feature_set=recipe["feature_set"])
    _, names = OUTPUT_FILES["training"]
    files = {name: output / filename for name, filename in names.items() if (output / filename).is_file()}
    unexpected = {path.name for path in output.iterdir()} - {path.name for path in files.values()}
    if unexpected:
        raise ValueError(f"The trainer wrote files the workflow does not publish: {sorted(unexpected)}")
    tried = form_analysis("estimators").MODEL_NAMES if recipe["model"] == "auto" else (recipe["model"],)
    if {name for name in files if name.startswith("cv_")} != {f"cv_{model}" for model in tried}:
        raise ValueError("Cross-validation tables do not match the estimators the recipe trains")
    return files


def receipt_inputs(manifest):
    return {name: manifest[name] for name in ("gold_run", "files", "trainer", "exercise_id", "recipe")}


def process(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    generated_at = datetime.now(timezone.utc)
    with staged_inputs(s3, manifest, bucket) as (work, gold_run_id):
        paths = train(work, gold_run_id, manifest, work / "model")
        for name, path in paths.items():
            upload(s3, *split_uri(output_uri(output, "training", name)), path)
    outputs = {name: object_info(s3, output_uri(output, "training", name)) for name in paths}
    receipt = {"request": request, "attempt_id": attempt_id, "outputs": outputs,
               "image": os.environ.get("WORKFLOW_IMAGE", "local"), "inputs": receipt_inputs(manifest),
               "gold_run_id": gold_run_id, "generated_at": generated_at.isoformat()}
    put_json(s3, bucket, prefix + "/processed.json", receipt)


def stable_report(path):
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    return {key: value for key, value in report.items() if key not in VOLATILE_REPORT_FIELDS}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_training(work, gold_run_id, accepted, recomputed, manifest):
    """The accepted outputs equal a retrain on the same inputs, and the saved model works."""
    if set(accepted) != set(recomputed):
        raise ValueError("A retrain on the pinned inputs writes a different set of outputs")
    for name, path in accepted.items():
        if name == "report":
            if stable_report(path) != stable_report(recomputed[name]):
                raise ValueError("report differs from a retrain on the pinned inputs")
        elif path.read_bytes() != recomputed[name].read_bytes():
            raise ValueError(f"{name} differs from a retrain on the pinned inputs")
    report = json.loads(accepted["report"].read_text(encoding="utf-8"))
    recipe = manifest["recipe"]
    gold = work / "gold" / gold_run_id
    if ({name: report["input_sha256"].get(f"{name}.parquet") for name in GOLD_TABLES}
            != {name: sha256(gold / f"{name}.parquet") for name in GOLD_TABLES}
            or report["manifest_sha256"] != sha256(work / "youtube_manifest.json")):
        raise ValueError("The report does not name the pinned gold tables and manifest")
    if (report["train_sources"] != recipe["train_sources"] or report["seed"] != recipe["seed"]
            or report["fit_assumed_normal"] != recipe["fit_assumed_normal"]
            or report["feature_set"] != recipe["feature_set"]
            or (recipe["model"] != "auto" and report["selected_model"] != recipe["model"])):
        raise ValueError("The report does not match the requested recipe")
    model = form_analysis("artifacts").load_model(accepted["model"])
    example = json.loads(accepted["example_input"].read_text(encoding="utf-8"))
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
    summary = {"gold_run_id": gold_run_id, "exercise_id": manifest["exercise_id"], "trainer": TRAINER,
               "selected_model": report["selected_model"], "train_sources": report["train_sources"],
               "feature_set": report["feature_set"], "model_input_version": report["model_input_version"],
               "counts": report["counts"], "scikit_learn": report["versions"]["scikit-learn"],
               "example_probability_correct": assessment.get("probability_correct")}
    report_doc = {**receipt, "verified": True, "summary": summary,
                  "verified_at": datetime.now(timezone.utc).isoformat()}
    put_json(s3, bucket, prefix + "/verified.json", report_doc)
