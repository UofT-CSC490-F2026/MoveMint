"""Leave-one-subject-out CV and a single final test for the sit-to-stand model ladder.

Fits rules_v1, logreg and lightgbm on the raw and relative feature sets, picks
the combo with the best mean CV balanced accuracy, and scores every test
participant once. Test participants never reach a fitting call.
"""

import argparse
from datetime import datetime, timezone
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from a2.pipelines.shared.config import LOCAL_CONFIG, PROJECT_ROOT, GoldConfig
from a2.pipelines.shared.gold_schema import (
    BASELINE_VERSION, REP_PREDICTION_SCHEMA, SPLIT_VERSION,
)
from a2.pipelines.shared.gold_validation import validate_predictions

from .evaluate import METRICS, false_alarm_check, summarise
from .rules import RAW_RULE_FEATURES, RELATIVE_RULE_FEATURES, RulesModel


LOGGER = logging.getLogger("movemint.models")
REPORTS_DIR = PROJECT_ROOT / "a2/models/reports"
RAW_FEATURES = (
    "rep_duration_ms", "rise_duration_ms", "rise_frac", "knee_angle_min_deg", "knee_angle_max_deg",
    "knee_rom_deg", "knee_peak_velocity_dps", "hip_angle_min_deg", "hip_angle_max_deg", "hip_rom_deg",
    "trunk_lean_max_deg", "pelvis_rise_m", "knee_asymmetry_mean_deg", "knee_asymmetry_max_deg", "jerk_norm",
)
FEATURE_SETS = {
    "raw": RAW_FEATURES,
    "relative": RAW_FEATURES + ("knee_rom_ratio_to_baseline", "rep_duration_ratio_to_baseline",
                                "knee_peak_velocity_norm", "knee_rom_pct_of_person_max",
                                "trunk_lean_delta_deg", "knee_asymmetry_delta_deg"),
}
RULE_FEATURES = {"raw": RAW_RULE_FEATURES, "relative": RELATIVE_RULE_FEATURES}
MODEL_NAMES = ("rules_v1", "logreg", "lightgbm")
CAVEATS = (
    "10 healthy subjects; small per-participant samples make the spread large.",
    "Incorrect reps were performed deliberately, not observed in patients.",
    "Training data is Kinect (UI-PRMD); deployment is MediaPipe on laptop webcams.",
    "No evidence yet that these results carry over to older adults.",
)


class FittedModel:
    def __init__(self, name, columns, estimator, threshold):
        self.name, self.columns, self.estimator, self.threshold = name, columns, estimator, threshold

    def predict_proba_correct(self, frame):
        X = frame[list(self.columns)].astype(float)
        if self.name == "rules_v1":
            return self.estimator.predict_proba_correct(X)
        return self.estimator.predict_proba(X)[:, 1]

    def explanation(self):
        if self.name == "rules_v1":
            return {"rules": self.estimator.rules}
        if self.name == "logreg":
            pipeline = self.estimator
            kept = pipeline.named_steps["impute"].get_feature_names_out(list(self.columns))
            coef = pipeline.named_steps["model"].coef_[0]
            return {"standardized_coefficients": dict(zip(map(str, kept), map(float, coef)))}
        return {"gain_importance": dict(zip(self.columns, map(float, self.estimator.booster_.feature_importance("gain"))))}


def fit_model(name, train, columns, rule_features, seed):
    """Fit one model on train rows only; every fitted parameter comes from these rows."""
    X, y = train[list(columns)].astype(float), train["y"].to_numpy(dtype=int)
    if name == "rules_v1":
        return FittedModel(name, rule_features, RulesModel(rule_features).fit(train, y), RulesModel.threshold)
    if name == "logreg":
        from sklearn.impute import SimpleImputer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler

        estimator = Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler()),
                              ("model", LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000))])
        return FittedModel(name, columns, estimator.fit(X, y), 0.5)
    if name == "lightgbm":
        from lightgbm import LGBMClassifier

        estimator = LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=7, min_child_samples=10,
                                   reg_lambda=1.0, random_state=seed, verbose=-1)
        return FittedModel(name, columns, estimator.fit(X, y), 0.5)
    raise ValueError(f"unknown model {name}")


def resolve_gold_run(gold_run=None, config=None):
    if gold_run is not None:
        return Path(gold_run)
    config = GoldConfig.load() if config is None else config
    latest = Path(config.output_uri) / "LATEST"
    if not latest.exists():
        raise ValueError(f"{latest}: no gold run found; run python -m a2.pipelines.gold first")
    return Path(config.output_uri) / latest.read_text(encoding="utf-8").strip()


def load_gold(run_dir):
    features = pq.read_table(Path(run_dir) / "rep_features.parquet").to_pandas()
    splits = pq.read_table(Path(run_dir) / "participant_splits.parquet").to_pandas()
    splits = splits[splits["split_version"] == SPLIT_VERSION]
    data = features.merge(splits[["participant_id", "split_role", "cv_fold"]], on="participant_id",
                          how="left", validate="many_to_one")
    if data["split_role"].isna().any():
        raise ValueError(f"{run_dir}: feature rows without a {SPLIT_VERSION} split")
    data = data[data["is_usable"]].reset_index(drop=True)
    data["y"] = data["label_correct"].astype(int)
    return data


def _prediction_rows(model, frame, run_id, eval_role, combo_versions):
    proba = np.clip(model.predict_proba_correct(frame), 0.0, 1.0)
    rows = []
    for (_, rep), p in zip(frame.iterrows(), proba):
        rows.append({
            "run_id": run_id, "recording_id": rep["recording_id"], "rep_index": int(rep["rep_index"]),
            "participant_id": rep["participant_id"], "eval_role": eval_role,
            "cv_fold": None if pd.isna(rep["cv_fold"]) else int(rep["cv_fold"]),
            "model_name": model.name, "predicted_proba_correct": float(p),
            "predicted_correct": bool(p >= model.threshold), "threshold": float(model.threshold),
            **combo_versions,
        })
    return rows


def run_training(data, *, seed=490, train_datasets=None, timestamp=None, fit=None):
    """Return (prediction rows, report dict) for all model x feature-set combos."""
    fit = fit_model if fit is None else fit
    timestamp = timestamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    pool = data[data["split_role"] == "train_pool"]
    available = sorted(pool["source_dataset"].unique())
    train_datasets = available if not train_datasets else sorted(train_datasets)
    unknown = set(train_datasets) - set(available)
    if unknown:
        raise ValueError(f"train datasets without train_pool participants: {sorted(unknown)}")
    pool = pool[pool["source_dataset"].isin(train_datasets)].copy()
    test = data[data["split_role"] == "test"].copy()
    extra = []
    if len(train_datasets) > 1:  # one-hot source only when several datasets are trained on
        for dataset in train_datasets:
            column = f"source_is_{dataset}"
            pool[column] = (pool["source_dataset"] == dataset).astype(float)
            test[column] = (test["source_dataset"] == dataset).astype(float)
            extra.append(column)
    gold_run_id = str(data["gold_run_id"].iloc[0])
    versions = {"feature_set_version": str(data["feature_set_version"].iloc[0]),
                "split_version": SPLIT_VERSION, "gold_run_id": gold_run_id}

    rows, combos = [], []
    folds = sorted(int(fold) for fold in pool["cv_fold"].dropna().unique())
    for feature_set, columns in FEATURE_SETS.items():
        columns = tuple(columns) + tuple(extra)
        for name in MODEL_NAMES:
            run_id = f"{name}-{feature_set}-{timestamp}"
            cv_rows = []
            for fold in folds:
                train, held_out = pool[pool["cv_fold"] != fold], pool[pool["cv_fold"] == fold]
                model = fit(name, train, columns, RULE_FEATURES[feature_set], seed)
                cv_rows += _prediction_rows(model, held_out, run_id, "cv_validation", versions)
            final = fit(name, pool, columns, RULE_FEATURES[feature_set], seed)
            test_rows = _prediction_rows(final, test, run_id, "test", versions) if len(test) else []
            rows += cv_rows + test_rows
            combos.append(_combo_report(name, feature_set, run_id, cv_rows, test_rows, data, final))
            LOGGER.info("%s: CV balanced accuracy %s", run_id,
                        _format(combos[-1]["cv"]["balanced_accuracy"]))
    ranked = sorted(combos, key=lambda c: (-(c["cv"]["balanced_accuracy"]["mean"] or 0),
                                           c["cv"]["balanced_accuracy"]["std"] or 0))
    report = {
        "timestamp": timestamp, "seed": seed, "train_datasets": train_datasets,
        "selected": {"model_name": ranked[0]["model_name"], "feature_set": ranked[0]["feature_set"],
                     "run_id": ranked[0]["run_id"]},
        "versions": {**versions, "baseline_version": BASELINE_VERSION},
        "n_reps": {"train_pool": int(len(pool)), "test": int(len(test))},
        "combos": combos, "caveats": list(CAVEATS),
    }
    return rows, report


def _labels(rows, data):
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    keys = data[["recording_id", "rep_index", "y", "source_dataset", "sensor", "camera_view"]]
    frame = frame.merge(keys, on=["recording_id", "rep_index"], how="left")
    frame["camera_view"] = frame["camera_view"].fillna("unknown")
    return frame


def _test_entry(group):
    """Full metrics when both labels are present, else the false-alarm check on correct reps."""
    if group["y"].nunique() > 1:
        return summarise(group)[0]
    return {"false_alarm_check": false_alarm_check(group)}


def _combo_report(name, feature_set, run_id, cv_rows, test_rows, data, model):
    cv_summary, cv_per_participant = summarise(_labels(cv_rows, data))
    test = {}
    test_frame = _labels(test_rows, data)
    for dataset, group in (test_frame.groupby("source_dataset") if len(test_frame) else ()):
        entry = {"sensor": str(group["sensor"].iloc[0]), **_test_entry(group)}
        # Per camera view, never pooled across datasets (one model is trained on all views).
        entry["by_camera_view"] = {view: {"n_reps": int(len(rows)), **_test_entry(rows)}
                                   for view, rows in group.groupby("camera_view", sort=True)}
        test[dataset] = entry
    return {"model_name": name, "feature_set": feature_set, "run_id": run_id, "cv": cv_summary,
            "cv_per_participant": cv_per_participant, "test": test, "explanation": model.explanation()}


def _format(metric):
    if metric is None or metric.get("mean") is None:
        return "n/a"
    return f"{metric['mean']:.3f} ± {metric['std']:.3f}"


def render_markdown(report):
    lines = [f"# Sit-to-stand model report {report['timestamp']}", "",
             f"Selected (best mean CV balanced accuracy): **{report['selected']['model_name']} / "
             f"{report['selected']['feature_set']}**", "",
             "Versions: " + ", ".join(f"{k}=`{v}`" for k, v in report["versions"].items()),
             f"Train datasets: {', '.join(report['train_datasets'])}; usable reps: "
             f"{report['n_reps']['train_pool']} train_pool, {report['n_reps']['test']} test.", "",
             "## Comparison", "",
             "Incorrect is the positive class. CV = leave-one-subject-out over train_pool, mean ± std across "
             "participants. Test = participants never used for fitting, scored once.", ""]
    test_sets = sorted({dataset for combo in report["combos"] for dataset in combo["test"]})
    header = ["Model", "Features"] + [f"CV {m}" for m in METRICS]
    for dataset in test_sets:
        sample = next(c["test"][dataset] for c in report["combos"] if dataset in c["test"])
        if "false_alarm_check" in sample:
            header.append(f"Test {dataset} false-alarm rate")
        else:
            header += [f"Test {dataset} {m}" for m in METRICS]
    lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for combo in report["combos"]:
        cells = [combo["model_name"], combo["feature_set"]] + [_format(combo["cv"][m]) for m in METRICS]
        for dataset in test_sets:
            entry = combo["test"].get(dataset, {})
            if "false_alarm_check" in entry:
                rate = entry["false_alarm_check"]["false_alarm_rate"]
                cells.append("n/a" if rate is None else f"{rate:.3f} ({entry['false_alarm_check']['n_correct_reps']} reps)")
            else:
                cells += [_format(entry.get(m)) for m in METRICS]
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "Test sensors: " + ", ".join(
        f"{d} = {next(c['test'][d]['sensor'] for c in report['combos'] if d in c['test'])}" for d in test_sets), ""]
    lines += ["## Test results by camera view", "",
              "Metrics within each dataset split by `camera_view`. Single-class views show the false-alarm "
              "rate on correct reps; others show balanced accuracy. Very few reps per view: read as a check, "
              "not a score.", ""]
    views = sorted({(d, v) for c in report["combos"] for d, e in c["test"].items()
                    for v in e.get("by_camera_view", {})})
    if views:
        header = ["Model", "Features"] + [f"{d} / {v}" for d, v in views]
        lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        for combo in report["combos"]:
            cells = [combo["model_name"], combo["feature_set"]]
            for dataset, view in views:
                entry = combo["test"].get(dataset, {}).get("by_camera_view", {}).get(view)
                if entry is None:
                    cells.append("n/a")
                elif "false_alarm_check" in entry:
                    rate = entry["false_alarm_check"]["false_alarm_rate"]
                    cells.append("n/a" if rate is None else f"FA {rate:.2f} ({entry['n_reps']})")
                else:
                    cells.append(f"BA {_format(entry['balanced_accuracy'])} ({entry['n_reps']})")
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    lines += ["## Pooled CV confusion (selected combo)", ""]
    selected = next(c for c in report["combos"] if c["run_id"] == report["selected"]["run_id"])
    lines += [f"- {k}: {v}" for k, v in selected["cv"]["confusion"].items()] + [""]
    lines += ["## Why a rep is flagged", "", "Fitted on all train_pool participants.", ""]
    for combo in report["combos"]:
        lines.append(f"### {combo['model_name']} / {combo['feature_set']}")
        explanation = combo["explanation"]
        if "rules" in explanation:
            for feature, rule in explanation["rules"].items():
                sign = ">=" if rule["direction"] == "ge" else "<="
                lines.append(f"- correct if `{feature}` {sign} {rule['threshold']:.4g} "
                             f"(train balanced accuracy {rule['train_balanced_accuracy']:.3f})")
        else:
            key = next(iter(explanation))
            ranked = sorted(explanation[key].items(), key=lambda item: -abs(item[1]))
            lines.append(f"{key.replace('_', ' ')} (largest first; positive coefficient = more likely correct):"
                         if key.endswith("coefficients") else f"{key.replace('_', ' ')} (largest first):")
            lines += [f"- `{feature}`: {value:.4g}" for feature, value in ranked]
        lines.append("")
    lines += ["## Caveats", ""] + [f"- {caveat}" for caveat in report["caveats"]] + [""]
    return "\n".join(lines)


def write_outputs(rows, report, predictions_dir, reports_dir):
    timestamp = report["timestamp"]
    validate_predictions(rows)
    paths = {"predictions": Path(predictions_dir) / f"{timestamp}.parquet",
             "report_json": Path(reports_dir) / f"{timestamp}.json",
             "report_md": Path(reports_dir) / f"{timestamp}.md"}
    for path in paths.values():
        if path.exists():
            raise FileExistsError(f"Output already exists: {path}")
    table = pa.Table.from_pylist(rows, schema=REP_PREDICTION_SCHEMA)
    table.validate(full=True)
    for path in paths.values():
        path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, paths["predictions"], compression="zstd")
    paths["report_json"].write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    paths["report_md"].write_text(render_markdown(report), encoding="utf-8")
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description="Train and compare sit-to-stand models on gold tables.")
    parser.add_argument("--gold-run", help="Gold run directory (default: <GOLD_OUTPUT_URI>/LATEST)")
    parser.add_argument("--train-datasets", nargs="+",
                        help="Datasets to train on (default: every dataset with train_pool participants)")
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--predictions-dir", help="Default: <GOLD_OUTPUT_URI>/predictions")
    parser.add_argument("--reports-dir", default=str(REPORTS_DIR))
    parser.add_argument("--config", type=Path, default=LOCAL_CONFIG)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        config = GoldConfig.load(args.config)
        run_dir = resolve_gold_run(args.gold_run, config)
        rows, report = run_training(load_gold(run_dir), seed=args.seed, train_datasets=args.train_datasets)
        predictions_dir = args.predictions_dir or Path(config.output_uri) / "predictions"
        for name, path in write_outputs(rows, report, predictions_dir, args.reports_dir).items():
            LOGGER.info("Saved %s: %s", name, path)
        LOGGER.info("Selected %s / %s", report["selected"]["model_name"], report["selected"]["feature_set"])
    except Exception as exc:
        LOGGER.error("Training failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
