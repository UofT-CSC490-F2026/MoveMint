"""Model registry: the selected model of each training run, its model card, and which one is current.

    a2/models/registry/<model_id>/model.joblib       fitted FittedModel (pickle; same package versions to load)
    a2/models/registry/<model_id>/model_card.json    what it is, how it was trained, how it scored
    a2/models/registry/<model_id>/export.json        plain-JSON model for the app (logreg / rules_v1 only)
    a2/models/registry/LATEST                        model_id of the newest registered model

``train.py`` saves the selected model with status ``candidate``. ``python -m a2.models.eval
--register`` runs the gate against the frozen baseline and sets the status to ``registered``
(and moves LATEST) or ``rejected``. Nothing is ever overwritten except a card's status block.
"""

import json
from pathlib import Path
import platform
import subprocess

from a2.pipelines.shared.config import PROJECT_ROOT

from .export import export_model


REGISTRY_DIR = PROJECT_ROOT / "a2/models/registry"
STATUSES = ("candidate", "registered", "rejected")


def _relative(path):
    path = Path(path).resolve()
    return str(path.relative_to(PROJECT_ROOT)) if path.is_relative_to(PROJECT_ROOT) else str(path)


def _git_commit():
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, capture_output=True, text=True,
                                timeout=20)
        commit = result.stdout.strip()
        if result.returncode != 0 or not commit:
            return None
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=PROJECT_ROOT,
                               capture_output=True, text=True, timeout=60).stdout.strip()
        return commit + ("+uncommitted" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return None


def _packages():
    versions = {"python": platform.python_version()}
    for name in ("numpy", "pandas", "sklearn", "lightgbm", "pyarrow"):
        try:
            versions[name] = __import__(name).__version__
        except ImportError:
            versions[name] = None
    return versions


def model_card(model, report, paths, model_id):
    selected = next(c for c in report["combos"] if c["run_id"] == report["selected"]["run_id"])
    cv = {k: v for k, v in selected["cv"].items() if k != "confusion"}
    return {
        "model_id": model_id,
        "status": "candidate",
        "created_at": report["timestamp"],
        "model_name": model.name,
        "feature_set": selected["feature_set"],
        "run_id": selected["run_id"],
        "input_features": list(model.columns),
        "threshold": float(model.threshold),
        "threshold_policy": report.get("threshold_policy"),
        "reference": {"method": report.get("reference", {}).get("method", "gold")},
        "gold_run_id": report["versions"]["gold_run_id"],
        "versions": report["versions"],
        "git_commit": _git_commit(),
        "packages": _packages(),
        "experiment": report.get("experiment"),
        "selection": report.get("selection"),
        "training_data": report.get("train_pool"),
        "excluded_participants": report.get("excluded_participants", []),
        "metrics": {"cv": cv, "cv_confusion": selected["cv"]["confusion"],
                    "cv_by_source": selected.get("cv_by_source"), "test": selected["test"]},
        "explanation": selected["explanation"],
        "artifacts": {"model": "model.joblib", "export": None,
                      "predictions": _relative(paths["predictions"]), "report": _relative(paths["report_md"])},
        "eval": None,
        "caveats": report["caveats"],
    }


def save_model(model, report, paths, registry_dir=REGISTRY_DIR):
    """Write the selected model, its card and (when supported) its JSON export; returns the directory."""
    import joblib

    model_id = f"{report['timestamp']}-{model.name}-{report['selected']['feature_set']}"
    model_dir = Path(registry_dir) / model_id
    if model_dir.exists():
        raise FileExistsError(f"Model already exists: {model_dir}")
    model_dir.mkdir(parents=True)
    joblib.dump(model, model_dir / "model.joblib")
    card = model_card(model, report, paths, model_id)
    export = export_model(model, reference_method=card["reference"]["method"], model_id=model_id)
    if export is not None:
        (model_dir / "export.json").write_text(json.dumps(export, indent=2) + "\n", encoding="utf-8")
        card["artifacts"]["export"] = "export.json"
    write_card(model_dir, card)
    return model_dir


def write_card(model_dir, card):
    (Path(model_dir) / "model_card.json").write_text(json.dumps(card, indent=2, sort_keys=True) + "\n",
                                                     encoding="utf-8")


def read_card(model_dir):
    return json.loads((Path(model_dir) / "model_card.json").read_text(encoding="utf-8"))


def find_by_predictions(predictions, registry_dir=REGISTRY_DIR):
    """The saved model whose training run wrote this predictions file (matched by file name), or None."""
    name = Path(predictions).name
    for card_path in sorted(Path(registry_dir).glob("*/model_card.json")):
        card = json.loads(card_path.read_text(encoding="utf-8"))
        if Path(card["artifacts"]["predictions"]).name == name:
            return card_path.parent
    return None


def register(model_dir, gate, eval_paths, registry_dir=REGISTRY_DIR):
    """Record an eval gate result on a model; a PASS registers it and moves LATEST to it."""
    card = read_card(model_dir)
    card["status"] = "registered" if gate["passed"] else "rejected"
    card["eval"] = {"gate": gate, **{k: _relative(v) for k, v in eval_paths.items()}}
    write_card(model_dir, card)
    if gate["passed"]:
        (Path(registry_dir) / "LATEST").write_text(card["model_id"] + "\n", encoding="utf-8")
    return card


def load_model(model_dir=None, registry_dir=REGISTRY_DIR):
    """(FittedModel, card, model_dir); default: the registry's LATEST registered model."""
    import joblib

    if model_dir is None:
        latest = Path(registry_dir) / "LATEST"
        if not latest.exists():
            raise ValueError(f"{latest}: no registered model; train, then run python -m a2.models.eval --register")
        model_dir = Path(registry_dir) / latest.read_text(encoding="utf-8").strip()
    model_dir = Path(model_dir)
    return joblib.load(model_dir / "model.joblib"), read_card(model_dir), model_dir
