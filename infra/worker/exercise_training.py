"""Cloud training for per-exercise form models (form_analysis.exercise_training), trainer "exercise_model".

The gold run is an accepted exercise_gold run. Synthetic faults are not a pinned input: they
are remade from that gold run and its pinned silver runs with the recipe's seed, both when
processing and when verifying, and the report records their SHA-256. training_worker calls
these functions for requests that name this trainer; staging, gate and publication work as
for sit-to-stand.
"""

from contextlib import contextmanager
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile

from data_pipeline.shared.config import PROJECT_ROOT
from .workflow_worker import (
    SILVER_DATASETS, download_pinned, get_json, output_tables, read_success, split_uri, staged_sources,
)

TRAINER = "exercise_model"
# Exercise -> synthetic generator module (its run(gold, silver, output, seed, per_fault, roles)).
EXERCISES = {"shoulder_abduction": "data_pipeline.synthetic_arm", "side_leg_raise": "data_pipeline.synthetic_leg"}
RECIPE_KEYS = {"seed", "synthetic_weight", "synthetic_per_fault", "synthetic_roles"}
RECIPE_FILE = "exercise_recipe.json"
GOLD_TABLES = ("movement_features", "participant_splits")
SYNTHETIC_FILE = "synthetic.parquet"
VOLATILE_REPORT_FIELDS = ("gold",)  # the staged gold folder's temporary path
BASELINE_MODEL = "baseline_model.joblib"


def form_analysis(module):
    root = str(PROJECT_ROOT / "form-analysis-model")
    if root not in sys.path:
        sys.path.insert(0, root)
    return importlib.import_module(f"form_analysis.{module}")


def default_recipe(exercise_id):
    """Synthetic faults from every person (test people's are test diagnostics only), at the recipe's weight."""
    weight = form_analysis("exercise_model").RECIPES[exercise_id]["synthetic_weight"]
    return {"seed": 490, "synthetic_weight": weight, "synthetic_per_fault": 2, "synthetic_roles": ["test", "train_pool"]}


def validate(manifest):
    if manifest.get("exercise_id") not in EXERCISES:
        raise ValueError(f"exercise_id must be one of {tuple(EXERCISES)} for the {TRAINER} trainer")
    recipe = manifest.get("recipe")
    if not isinstance(recipe, dict) or set(recipe) != RECIPE_KEYS:
        raise ValueError(f"The recipe must have exactly these fields: {sorted(RECIPE_KEYS)}")
    if type(recipe["seed"]) is not int or recipe["seed"] < 0:
        raise ValueError("seed must be an integer >= 0")
    weight = recipe["synthetic_weight"]
    if weight is not None and (type(weight) not in (int, float) or not 0 < weight < 1):
        raise ValueError("synthetic_weight must be null (real reps only) or strictly between 0 and 1")
    if type(recipe["synthetic_per_fault"]) is not int or recipe["synthetic_per_fault"] < 1:
        raise ValueError("synthetic_per_fault must be an integer >= 1")
    roles = recipe["synthetic_roles"]
    if not isinstance(roles, list) or not roles or not set(roles) <= {"train_pool", "test"} or len(set(roles)) != len(roles):
        raise ValueError("synthetic_roles must list train_pool and/or test, once each")
    return manifest


def request_files(recipe, directory):
    """The one pinned source of an exercise training request: its recipe, as a file."""
    path = Path(directory) / RECIPE_FILE
    path.write_text(json.dumps(recipe, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return {RECIPE_FILE: path}


def gold_record(s3, manifest, cleaned_bucket):
    record = read_success(s3, manifest["gold_run"], cleaned_bucket)
    if record["request"]["dataset"] != "exercise_gold":
        raise ValueError(f"The {TRAINER} trainer needs an accepted exercise_gold run")
    return record


def silver_runs(s3, record):
    """The silver runs an exercise gold run was built from, read from its pinned verification."""
    entry = record["verification"]
    verified, content = get_json(s3, *split_uri(entry["uri"]), entry["version_id"])
    if (len(content) != entry["size"] or hashlib.sha256(content).hexdigest() != entry["sha256"]
            or verified.get("verified") is not True or verified.get("outputs") != record["outputs"]):
        raise ValueError("Exercise gold verification changed")
    return verified["inputs"]["silver_runs"]


@contextmanager
def staged_inputs(s3, manifest, cleaned_bucket):
    """Work directory with gold/<gold_run_id>/ and silver/<folder>/; yields (work, gold_run_id)."""
    with staged_sources(s3, manifest, lambda root: {RECIPE_FILE}) as root, \
            tempfile.TemporaryDirectory(prefix="movemint-exercise-training-") as directory:
        if json.loads((root / RECIPE_FILE).read_text(encoding="utf-8")) != manifest["recipe"]:
            raise ValueError("The pinned recipe file differs from the request recipe")
        work = Path(directory)
        record = gold_record(s3, manifest, cleaned_bucket)
        gold_run_id = record["request"]["run_id"]
        for name in GOLD_TABLES:
            entry = record["outputs"][name]
            download_pinned(s3, *split_uri(entry["uri"]), entry, work / "gold" / gold_run_id / f"{name}.parquet")
        if manifest["recipe"]["synthetic_weight"] is not None:
            for ref in silver_runs(s3, record):
                silver = read_success(s3, ref, cleaned_bucket)
                if silver["request"]["dataset"] not in SILVER_DATASETS:
                    raise ValueError(f"Exercise gold input is not a silver run: {ref['run_id']}")
                folder, names = output_tables(silver["request"]["dataset"])
                for name in names:
                    entry = silver["outputs"][name]
                    download_pinned(s3, *split_uri(entry["uri"]), entry, work / "silver" / folder / f"{name}.parquet")
        if manifest["baseline_run"] is not None:
            baseline = read_success(s3, manifest["baseline_run"], cleaned_bucket)
            if (baseline["request"]["dataset"] != "training" or baseline["summary"].get("trainer") != TRAINER
                    or baseline["summary"].get("exercise_id") != manifest["exercise_id"]):
                raise ValueError(f"baseline_run must be an accepted {TRAINER} run for {manifest['exercise_id']}")
            for name, filename in (("report", "baseline_report.json"), ("model", BASELINE_MODEL)):
                entry = baseline["outputs"][name]
                download_pinned(s3, *split_uri(entry["uri"]), entry, work / filename)
        yield work, gold_run_id


def train(work, gold_run_id, manifest, output):
    """Remake synthetic faults (if the recipe fits them) into output's sibling, then train into output."""
    recipe = manifest["recipe"]
    gold = work / "gold" / gold_run_id
    synthetic = None
    if recipe["synthetic_weight"] is not None:
        synthetic = output.parent / f"{output.name}-{SYNTHETIC_FILE}"
        generator = importlib.import_module(EXERCISES[manifest["exercise_id"]])
        generator.run(gold, work / "silver", synthetic, seed=recipe["seed"], per_fault=recipe["synthetic_per_fault"],
                      roles=tuple(recipe["synthetic_roles"]))
    form_analysis("exercise_training").train(gold, output, exercise_id=manifest["exercise_id"], synthetic=synthetic,
                                             synthetic_weight=recipe["synthetic_weight"], seed=recipe["seed"])
    return synthetic


def stable_report(report):
    report = {key: value for key, value in report.items() if key not in VOLATILE_REPORT_FIELDS}
    if report.get("synthetic"):
        report["synthetic"] = {key: value for key, value in report["synthetic"].items() if key != "path"}
    return report


def gate_view(report):
    """The report in the shape training_worker.gate compares: test metrics per source."""
    return None if report is None else {"test": {report["exercise_id"]: report.get("test_rates") or {}}}


def same_people_views(work, gold_run_id, manifest, candidate_model):
    """(candidate view, baseline view, people): both models scored on the same reps, in gate_view's shape.

    Each report's own test rates come from its own gold run's test people, which a fresh split
    redraws; comparing those would judge the two models on different people. So both are scored on
    this gold run's test people, leaving out anyone in the baseline's training group (its cv_people),
    whose reps the baseline has already seen.
    """
    import joblib

    form_analysis("exercise_model")  # the pickled models' module must be importable
    score = form_analysis("exercise_training").rescore_test
    seen = json.loads((work / "baseline_report.json").read_text(encoding="utf-8"))["cv_people"]
    gold, exercise_id = work / "gold" / gold_run_id, manifest["exercise_id"]
    baseline = score(joblib.load(work / BASELINE_MODEL), gold, exercise_id, exclude=seen)
    candidate = score(joblib.load(candidate_model), gold, exercise_id, exclude=seen)
    return ({"test": {exercise_id: candidate["test_rates"]}}, {"test": {exercise_id: baseline["test_rates"]}},
            baseline["test_people"])


def check_report(work, gold_run_id, report, synthetic, manifest):
    """The report names the pinned gold tables, the remade synthetic faults and the requested recipe."""
    gold = work / "gold" / gold_run_id
    sha256 = form_analysis("exercise_training").sha256
    if report["input_sha256"] != {f"{name}.parquet": sha256(gold / f"{name}.parquet") for name in GOLD_TABLES}:
        raise ValueError("The report does not name the pinned gold tables")
    recipe = manifest["recipe"]
    if recipe["synthetic_weight"] is None:
        if report["synthetic"] is not None:
            raise ValueError("The report fitted synthetic faults the recipe did not ask for")
    elif (report["synthetic"] is None or report["synthetic"]["sha256"] != sha256(synthetic)
            or report["synthetic"]["source_roles"] != sorted(recipe["synthetic_roles"])
            or report["recipe"]["synthetic_weight"] != recipe["synthetic_weight"]):
        raise ValueError("The report does not name the remade synthetic faults and weight")
    if report["exercise_id"] != manifest["exercise_id"] or report["seed"] != recipe["seed"]:
        raise ValueError("The report does not match the requested recipe")


def check_model(path, example_path):
    """The saved model loads and scores its own example input."""
    import joblib

    model = joblib.load(path)
    example = json.loads(Path(example_path).read_text(encoding="utf-8"))
    prediction = model.predict(example["rep"], example["references"])
    if prediction["incorrect"] is None:
        raise ValueError("The saved model does not score its own example input")
    return prediction


def summary(report, prediction):
    return {"exercise_id": report["exercise_id"], "trainer": TRAINER, "selected_model": "logistic",
            "model_input_version": report["input_version"], "counts": report["test"],
            "test_rates": report["test_rates"], "scikit_learn": report["sklearn"],
            "example_probability_incorrect": prediction["probability"]}
