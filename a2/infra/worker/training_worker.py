"""Model training on Fargate: train on an accepted gold run, evaluate against the frozen baseline, gate.

The request pins an accepted gold run plus uploaded files: the experiment config, the YouTube
annotation manifest (which marks AI-generated videos), and the frozen baseline's predictions,
training report and gold tables. Processing trains, saves the selected model, evaluates it and
records the gate (registered or rejected) on its model card. The run's SUCCESS.json is the
cloud registry entry; the git registry under a2/models/registry is unchanged.

Verification does not retrain (multithreaded LightGBM is not guaranteed bit-identical). It checks
the predictions against gold and the split, reloads the model, and recomputes the deterministic
evaluation and gate from the stored predictions.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile

import pyarrow.parquet as pq

from a2.pipelines.shared.gold_schema import REP_PREDICTION_SCHEMA
from a2.pipelines.shared.gold_validation import validate_predictions
from .workflow_worker import (
    OUTPUT_FILES, check_identity, check_outputs, check_reference, download_pinned, get_json, load_request_manifest,
    object_info, output_uri, put_json, read_success, split_uri, staged_sources, upload,
)


TIMESTAMP = re.compile(r"\d{8}T\d{6}Z")
GOLD_TABLES = ("rep_features", "participant_splits")


def load_manifest(s3, request, raw_bucket, cleaned_bucket):
    if request["dataset"] != "training":
        raise ValueError("Expected a training request")
    manifest = load_request_manifest(s3, request, raw_bucket)
    check_reference(manifest.get("gold_run"), cleaned_bucket)
    for name, minimum in (("n_bootstrap", 1), ("seed", 0)):
        if type(manifest.get(name)) is not int or manifest[name] < minimum:
            raise ValueError(f"{name} must be an integer >= {minimum}")
    return manifest


def baseline_files(paths):
    """(predictions stem, baseline gold run ID) of the one frozen baseline among the uploaded paths."""
    predictions = [p for p in paths if PurePosixPath(p).parent == PurePosixPath("baseline/predictions")]
    if len(predictions) != 1 or not TIMESTAMP.fullmatch(PurePosixPath(predictions[0]).stem):
        raise ValueError("Upload exactly one baseline/predictions/<timestamp>.parquet")
    gold_dirs = {PurePosixPath(p).parts[2] for p in paths if PurePosixPath(p).parts[:2] == ("baseline", "gold")}
    if len(gold_dirs) != 1:
        raise ValueError("Upload exactly one baseline/gold/<gold_run_id>/ directory")
    return PurePosixPath(predictions[0]).stem, gold_dirs.pop()


def source_files(root):
    """The complete upload: config, manifest, and the frozen baseline's predictions, report and gold tables."""
    paths = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    stem, gold_run_id = baseline_files(paths)
    baseline_gold = pq.read_table(root / f"baseline/predictions/{stem}.parquet", columns=["gold_run_id"])
    if set(baseline_gold.column("gold_run_id").to_pylist()) != {gold_run_id}:
        raise ValueError("Baseline predictions must come from the uploaded baseline gold run")
    return {"experiment.json", "youtube_manifest.json", f"baseline/predictions/{stem}.parquet",
            f"baseline/reports/{stem}.json", *(f"baseline/gold/{gold_run_id}/{name}.parquet" for name in GOLD_TABLES)}


@contextmanager
def staged_inputs(s3, manifest, cleaned_bucket):
    """Work directory laid out like the local repository: gold/<run>/, gold/predictions/, reports/.

    Yields (work, candidate gold run ID, baseline predictions path).
    """
    with staged_sources(s3, manifest, source_files) as root, \
            tempfile.TemporaryDirectory(prefix="movemint-training-") as directory:
        work = Path(directory)
        stem, baseline_gold = baseline_files({entry["path"] for entry in manifest["files"]})
        record = read_success(s3, manifest["gold_run"], cleaned_bucket)
        if record["request"]["dataset"] != "gold":
            raise ValueError("gold_run must be an accepted gold run")
        gold_run_id = record["summary"]["gold_run_id"]
        if gold_run_id == baseline_gold:
            raise ValueError("The candidate and baseline gold runs must differ")
        for name in GOLD_TABLES:
            entry = record["outputs"][name]
            download_pinned(s3, *split_uri(entry["uri"]), entry, work / "gold" / gold_run_id / f"{name}.parquet")
        shutil.copytree(root / "baseline" / "gold" / baseline_gold, work / "gold" / baseline_gold)
        baseline = work / "gold" / "predictions" / f"{stem}.parquet"
        baseline.parent.mkdir(parents=True)
        shutil.copyfile(root / f"baseline/predictions/{stem}.parquet", baseline)
        (work / "reports").mkdir()
        shutil.copyfile(root / f"baseline/reports/{stem}.json", work / "reports" / f"{stem}.json")
        for name in ("experiment.json", "youtube_manifest.json"):
            shutil.copyfile(root / name, work / name)
        yield work, gold_run_id, baseline


@contextmanager
def youtube_manifest(path):
    """Point the AI-generated-participant lookup at the pinned manifest; it otherwise reads the repository's."""
    from a2.models import experiment

    previous, experiment.YOUTUBE_MANIFEST = experiment.YOUTUBE_MANIFEST, Path(path)
    try:
        yield
    finally:
        experiment.YOUTUBE_MANIFEST = previous


def evaluate(work, predictions, baseline, manifest, timestamp):
    from a2.models.eval import run_evaluation

    with youtube_manifest(work / "youtube_manifest.json"):
        return run_evaluation(predictions, baseline, work / "gold", reports_dir=work / "reports",
                              n_bootstrap=manifest["n_bootstrap"], seed=manifest["seed"], timestamp=timestamp)


def train(work, gold_run_id, baseline, manifest, timestamp):
    """Train, save the selected model, evaluate it against the baseline and record the gate."""
    from a2.models.eval import write_outputs as write_eval
    from a2.models.experiment import load_experiment
    from a2.models.registry import read_card, register, save_model, write_card
    from a2.models.train import load_gold, run_training, write_outputs

    if f"{timestamp}.parquet" == baseline.name:
        raise ValueError("The training timestamp must differ from the baseline's")
    experiment = load_experiment(work / "experiment.json")
    fitted = {}
    with youtube_manifest(work / "youtube_manifest.json"):
        rows, report = run_training(load_gold(work / "gold" / gold_run_id), experiment=experiment,
                                    timestamp=timestamp, fitted_out=fitted)
    paths = write_outputs(rows, report, work / "gold" / "predictions", work / "reports")
    model_dir = save_model(fitted[report["selected"]["run_id"]], report, paths, work / "registry")
    result = evaluate(work, paths["predictions"], baseline, manifest, timestamp)
    gate = result["comparison"]["gate"]
    result["registry"] = {"model_id": read_card(model_dir)["model_id"],
                          "status": "registered" if gate["passed"] else "rejected"}
    eval_paths = write_eval(result, work / "evals")
    card = register(model_dir, gate, eval_paths, work / "registry")
    # Name the attempt's own files instead of this container's temporary paths.
    card["artifacts"].update(predictions="predictions.parquet", report="report.md")
    card["eval"].update(json="eval.json", md="eval.md")
    write_card(model_dir, card)
    outputs = {"predictions": paths["predictions"], "report": paths["report_json"], "report_md": paths["report_md"],
               "eval": eval_paths["json"], "eval_md": eval_paths["md"], "model": model_dir / "model.joblib",
               "model_card": model_dir / "model_card.json"}
    if (model_dir / "export.json").exists():
        outputs["export"] = model_dir / "export.json"
    return outputs


def receipt_inputs(manifest):
    return {"gold_run": manifest["gold_run"], "files": manifest["files"],
            "n_bootstrap": manifest["n_bootstrap"], "seed": manifest["seed"]}


def process(s3, request, manifest, attempt_id, output):
    bucket, prefix = split_uri(output)
    generated_at = datetime.now(timezone.utc)
    timestamp = generated_at.strftime("%Y%m%dT%H%M%SZ")
    with staged_inputs(s3, manifest, bucket) as (work, gold_run_id, baseline):
        paths = train(work, gold_run_id, baseline, manifest, timestamp)
        for name, path in paths.items():
            upload(s3, *split_uri(output_uri(output, "training", name)), path)
    outputs = {name: object_info(s3, output_uri(output, "training", name)) for name in paths}
    receipt = {"request": request, "attempt_id": attempt_id, "outputs": outputs,
               "image": os.environ.get("WORKFLOW_IMAGE", "local"), "inputs": receipt_inputs(manifest),
               "gold_run_id": gold_run_id, "timestamp": timestamp, "generated_at": generated_at.isoformat()}
    put_json(s3, bucket, prefix + "/processed.json", receipt)


def canonical(value):
    """JSON text for comparing reports; NaN metrics compare equal to themselves this way."""
    return json.dumps(value, sort_keys=True)


def check_training(work, gold_run_id, files, receipt):
    """Predictions match gold and the split; the model, card, report and export agree with each other."""
    import joblib

    from a2.models.fitted import FittedModel
    from a2.models.train import load_gold

    table = pq.read_table(files["predictions"])
    if not table.schema.remove_metadata().equals(REP_PREDICTION_SCHEMA.remove_metadata()):
        raise ValueError("Predictions do not match the GoldRepPrediction schema")
    rows = table.to_pylist()
    validate_predictions(rows)
    gold = load_gold(work / "gold" / gold_run_id)
    roles = dict(zip(gold["participant_id"], gold["split_role"]))
    usable = set(zip(gold["recording_id"], gold["rep_index"]))
    participants = dict(zip(zip(gold["recording_id"], gold["rep_index"]), gold["participant_id"]))
    for row in rows:
        key = (row["recording_id"], row["rep_index"])
        if row["gold_run_id"] != gold_run_id or key not in usable:
            raise ValueError(f"Prediction {key} is not a usable rep of gold run {gold_run_id}")
        expected_role = "test" if row["eval_role"] == "test" else "train_pool"
        if roles[participants[key]] != expected_role:
            raise ValueError(f"{row['eval_role']} prediction {key} belongs to a {roles[participants[key]]} participant")
    report = json.loads(files["report"].read_text(encoding="utf-8"))
    card = json.loads(files["model_card"].read_text(encoding="utf-8"))
    evaluation = json.loads(files["eval"].read_text(encoding="utf-8"))
    selected = report["selected"]["run_id"]
    gate = evaluation["comparison"]["gate"]
    if (report["timestamp"] != receipt["timestamp"] or report["versions"]["gold_run_id"] != gold_run_id
            or selected not in {row["run_id"] for row in rows} or card["run_id"] != selected
            or card["status"] != ("registered" if gate["passed"] else "rejected")
            or card["eval"]["gate"] != gate or evaluation["registry"]["model_id"] != card["model_id"]):
        raise ValueError("Report, model card and evaluation disagree")
    model = joblib.load(files["model"])
    if (not isinstance(model, FittedModel) or model.name != card["model_name"]
            or list(model.columns) != card["input_features"] or float(model.threshold) != card["threshold"]):
        raise ValueError("The saved model does not match its card")
    if "export" in files and json.loads(files["export"].read_text(encoding="utf-8"))["model_id"] != card["model_id"]:
        raise ValueError("The export belongs to a different model")
    return report, card, evaluation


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
    with staged_inputs(s3, manifest, bucket) as (work, gold_run_id, baseline):
        if gold_run_id != receipt.get("gold_run_id"):
            raise ValueError("The receipt names a different gold run")
        accepted = {name: download_pinned(s3, *split_uri(entry["uri"]), entry, work / "accepted" / files[name])
                    for name, entry in receipt["outputs"].items()}
        report, card, evaluation = check_training(work, gold_run_id, accepted, receipt)
        # The evaluation and gate are deterministic: recompute them from the stored predictions.
        timestamp = receipt["timestamp"]
        shutil.copyfile(accepted["predictions"], work / "gold" / "predictions" / f"{timestamp}.parquet")
        shutil.copyfile(accepted["report"], work / "reports" / f"{timestamp}.json")
        recomputed = evaluate(work, work / "gold" / "predictions" / f"{timestamp}.parquet", baseline, manifest, timestamp)
        for section, part in (("candidate", "combos"), ("baseline", "combos"), ("comparison", None)):
            ours, stored = recomputed[section], evaluation[section]
            if canonical(ours[part] if part else ours) != canonical(stored[part] if part else stored):
                raise ValueError(f"Stored {section} evaluation differs from a recomputation")
        prediction_rows = pq.read_metadata(accepted["predictions"]).num_rows
    gate = evaluation["comparison"]["gate"]
    summary = {"gold_run_id": gold_run_id, "timestamp": timestamp, "model_id": card["model_id"],
               "status": card["status"], "gate": {"passed": gate["passed"], "reasons": gate["reasons"]},
               "selected": {name: report["selected"][name] for name in ("run_id", "model_name", "feature_set")},
               "experiment": (report.get("experiment") or {}).get("name"),
               "prediction_rows": prediction_rows}
    report_doc = {**receipt, "verified": True, "summary": summary,
                  "verified_at": datetime.now(timezone.utc).isoformat()}
    put_json(s3, bucket, prefix + "/verified.json", report_doc)
