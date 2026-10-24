"""Export a fitted model as plain JSON the app can score without scikit-learn.

Supported: ``logreg`` (median impute -> standardize -> logistic regression) and ``rules_v1``.
Other models are saved only as ``model.joblib``. ``score_export`` is the reference scorer: the
app's implementation (Python or JavaScript) must return the same numbers; ``tests/test_export.py``
checks it against the scikit-learn model.

Inputs are gold feature values for one rep. The person-relative ones need the person's
reference reps (``a2/models/reference.py``): in the app, the calibration reps.

    python -m a2.models.export                      # registry LATEST -> <model dir>/export.json
    python -m a2.models.export --model-dir a2/models/registry/<model_id> --out app/model.json
"""

import argparse
import json
import logging
import math
from pathlib import Path

from .reference import N_REFERENCE_REPS, RELATIVE_COLUMNS


LOGGER = logging.getLogger("movemint.models.export")
FORMAT = "movemint-rep-classifier/1"
EXPORTABLE = ("logreg", "rules_v1")


def export_model(model, *, reference_method, model_id=None):
    """JSON-ready dict for a FittedModel, or None when the model type has no JSON export."""
    if model.name not in EXPORTABLE:
        return None
    out = {
        "format": FORMAT, "model_id": model_id, "model_name": model.name,
        "positive_class": "correct",
        "decision": "a rep is correct when proba_correct >= threshold; otherwise it is flagged",
        "threshold": float(model.threshold),
        "reference": {
            "method": reference_method, "n_reference_reps": N_REFERENCE_REPS,
            "relative_features": list(RELATIVE_COLUMNS),
            "note": "relative features compare a rep with the median of the person's reference (calibration) "
                    "reps; see a2/models/reference.py",
        },
    }
    if model.name == "logreg":
        pipeline = model.estimator
        impute, scale, logistic = (pipeline.named_steps[k] for k in ("impute", "scale", "model"))
        if list(logistic.classes_) != [0, 1]:
            raise ValueError(f"unexpected classes {logistic.classes_}")
        columns = list(model.columns)
        kept = [str(c) for c in impute.get_feature_names_out(columns)]
        medians = dict(zip(columns, impute.statistics_))
        out["features"] = [
            {"name": name, "impute": float(medians[name]), "mean": float(mean), "scale": float(sd),
             "coefficient": float(coef)}
            for name, mean, sd, coef in zip(kept, scale.mean_, scale.scale_, logistic.coef_[0])]
        out["intercept"] = float(logistic.intercept_[0])
        out["ignored_inputs"] = [c for c in columns if c not in kept]  # all-NULL in training
    else:
        out["rules"] = [{"name": name, **rule} for name, rule in model.estimator.rules.items()]
    return out


def _number(value):
    if value is None:
        return None
    value = float(value)
    return None if math.isnan(value) else value


def score_export(export, rep):
    """Probability that one rep (dict of feature values; None/NaN = missing) is correct."""
    if export["model_name"] == "logreg":
        z = export["intercept"]
        for feature in export["features"]:
            value = _number(rep.get(feature["name"]))
            value = feature["impute"] if value is None else value
            z += feature["coefficient"] * (value - feature["mean"]) / feature["scale"]
        return 1.0 / (1.0 + math.exp(-z))
    if export["model_name"] == "rules_v1":
        passed = evaluated = 0
        for rule in export["rules"]:
            value = _number(rep.get(rule["name"]))
            if value is None:
                continue  # a missing feature skips its rule
            evaluated += 1
            passed += value >= rule["threshold"] if rule["direction"] == "ge" else value <= rule["threshold"]
        return passed / evaluated if evaluated else 1.0
    raise ValueError(f"no scorer for {export['model_name']}")


def predict_export(export, rep):
    proba = score_export(export, rep)
    return {"proba_correct": proba, "correct": proba >= export["threshold"]}


def main(argv=None):
    from .registry import load_model

    parser = argparse.ArgumentParser(description="Write a registered model's JSON export.")
    parser.add_argument("--model-dir", help="Registry model directory (default: registry LATEST)")
    parser.add_argument("--out", help="Output JSON path (default: <model dir>/export.json)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        model, card, model_dir = load_model(args.model_dir)
        export = export_model(model, reference_method=card["reference"]["method"], model_id=card["model_id"])
        if export is None:
            raise ValueError(f"{card['model_name']} has no JSON export (supported: {', '.join(EXPORTABLE)})")
        out = Path(args.out) if args.out else Path(model_dir) / "export.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(export, indent=2) + "\n", encoding="utf-8")
        LOGGER.info("Saved export: %s", out)
    except Exception as exc:
        LOGGER.error("Export failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
