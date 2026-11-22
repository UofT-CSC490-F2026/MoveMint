"""Participant-held-out model selection and one final evaluation of the winner."""

from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import balanced_accuracy_score, confusion_matrix, roc_auc_score

from .data import FEATURES, KEYS, RAW_COLUMNS, ROOT, load_gold, prepare_references
from .model import FormModel, MODEL_NAMES, fit_estimator


def metrics(rows: pd.DataFrame) -> dict:
    """Incorrect is the positive class; single-class groups have no balanced accuracy."""
    y = ~rows.label_correct.to_numpy(dtype=bool)
    predicted = rows.probability_correct.to_numpy() < 0.5
    tn, fp, fn, tp = confusion_matrix(y, predicted, labels=[False, True]).ravel()
    both = len(set(y)) == 2
    per_person = [float(balanced_accuracy_score(~group.label_correct.astype(bool),
                  group.probability_correct < 0.5))
                  for _, group in rows.groupby("participant_id") if group.label_correct.nunique() == 2]
    return {
        "n_reps": len(rows), "n_participants": int(rows.participant_id.nunique()),
        "balanced_accuracy": float(balanced_accuracy_score(y, predicted)) if both else None,
        "participant_mean_balanced_accuracy": float(np.mean(per_person)) if per_person else None,
        "participant_std_balanced_accuracy": float(np.std(per_person)) if per_person else None,
        "false_alarm_rate": float(fp / (fp + tn)) if fp + tn else None,
        "incorrect_detection_rate": float(tp / (tp + fn)) if tp + fn else None,
        "roc_auc": float(roc_auc_score(y, 1 - rows.probability_correct)) if both else None,
        "confusion_matrix": [[int(tn), int(fp)], [int(fn), int(tp)]],
    }


def source_metrics(rows: pd.DataFrame) -> dict:
    return {str(source): metrics(group) for source, group in rows.groupby("source_dataset")}


def predictions(estimator, rows: pd.DataFrame) -> pd.DataFrame:
    result = rows[KEYS + ["participant_id", "source_dataset", "label_correct"]].copy()
    result["probability_correct"] = estimator.predict_proba(rows[list(estimator.feature_names_in_)].astype(float))[:, 1]
    return result


def cross_validate(pool: pd.DataFrame, *, train_sources: tuple[str, ...], seed: int, features=FEATURES) -> tuple[dict, list]:
    """Validate every pool participant; fit only requested sources, excluding that person."""
    results = {name: [] for name in MODEL_NAMES}
    audit = []
    for person, validation in pool.groupby("participant_id", sort=True):
        train = pool[(pool.participant_id != person) & pool.source_dataset.isin(train_sources)]
        audit.append({"validation_participant": person,
                      "training_participants": sorted(train.participant_id.unique().tolist())})
        for name in MODEL_NAMES:
            estimator = (fit_estimator(name, train, seed) if features == FEATURES else
                         fit_estimator(name, train, seed, features=features))
            result = predictions(estimator, validation)
            result["held_out_participant"] = person
            results[name].append(result)
    return {name: pd.concat(parts, ignore_index=True) for name, parts in results.items()}, audit


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def train(gold_run: Path, output: Path, *, seed: int = 490,
          train_sources: tuple[str, ...] = ("ui_prmd",),
          selection_source: str = "ui_prmd",
          manifest: Path = ROOT / "a2/data/sample-raw-data/manifests/youtube.json") -> dict:
    """Write an immutable candidate model, split audit, real-rep predictions and report."""
    if output.exists():
        raise ValueError(f"{output}: refusing to overwrite an existing run")
    raw = load_gold(gold_run)
    from a2.pipelines.shared.movement_features import FEATURES as EXTRA, VERSION
    expanded = "movement_feature_version" in raw.columns
    features = FEATURES + EXTRA if expanded else FEATURES
    manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
    ai_videos = [s["video_id"] for s in manifest_data["sources"] if s.get("ai_generated")]
    ai_hit = raw.recording_id.map(lambda name: any(name.startswith(f"youtube:{v}_") for v in ai_videos))
    ai_people = set(raw.loc[ai_hit, "participant_id"])
    eligible = raw[raw.is_usable & ~raw.participant_id.isin(ai_people)].copy()
    # Dataset labels are supplied by UI-PRMD; web/manual labels need an explicit review.
    reviewed = eligible.label_source.eq("dataset") | eligible.label_reviewed.eq(True)
    eligible = eligible[reviewed].copy()
    rows, calibration = prepare_references(eligible)
    # Match the inference gate: missing asymmetry is allowed, other signals are required.
    complete = np.isfinite(rows[list(FEATURES[:5])].to_numpy(dtype=float)).all(axis=1)
    if expanded:
        complete &= np.isfinite(rows[list(EXTRA)].to_numpy(dtype=float)).any(axis=1)
    rows = rows[complete].copy()
    pool, test = rows[rows.split_role == "train_pool"], rows[rows.split_role == "test"]
    if pool.participant_id.nunique() < 2 or test.empty:
        raise ValueError("need at least two training-pool participants and a nonempty frozen test set")
    if not set(train_sources).issubset(set(pool.source_dataset)):
        raise ValueError("a requested training source has no eligible training reps")
    cv, audit = cross_validate(pool, train_sources=train_sources, seed=seed, features=features)
    summaries = {name: source_metrics(frame) for name, frame in cv.items()}
    def selection_score(name):
        value = summaries[name].get(selection_source, {}).get("participant_mean_balanced_accuracy")
        if value is None:
            raise ValueError(f"{selection_source}: selection needs CV participants with both labels")
        return value
    # Stable iteration favours logistic regression on an exact tie. Test is never used here.
    winner = max(MODEL_NAMES, key=selection_score)
    fitting = pool[pool.source_dataset.isin(train_sources)]
    estimator = fit_estimator(winner, fitting, seed, features=features)
    tested = predictions(estimator, test)
    model = FormModel(winner, estimator, input_features=features,
                      model_input_version=VERSION if expanded else "six_features_v1",
                      untrained_features=tuple(name for name in features if fitting[name].nunique() < 2))
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(), "status": "research_candidate",
        "selected_model": winner, "selection_source": selection_source,
        "selection_rule": "highest participant-mean CV balanced accuracy; logistic wins exact ties",
        "train_sources": list(train_sources), "seed": seed, "threshold": 0.5,
        "features": list(features), "model_input_version": model.model_input_version,
        "feature_coverage_training": {name: {"observed_reps": int(fitting[name].notna().sum()),
            "total_reps": len(fitting), "distinct_values": int(fitting[name].nunique())} for name in features}, "feature_set_version": "fs_v1", "split_version": "split_v1",
        "calibration_policy": "first 3 usable reviewed reps per participant in recording_id, rep_index order; label-free; excluded from fitting and scoring",
        "gold_run": str(gold_run.resolve()),
        "input_sha256": {name: sha256(gold_run / name) for name in
                         ("rep_features.parquet", "participant_splits.parquet")},
        "manifest_sha256": sha256(manifest),
        "versions": {name: importlib.metadata.version(name) for name in
                     ("numpy", "pandas", "scipy", "scikit-learn", "pyarrow", "joblib")},
        "counts": {"input_reps": len(raw), "eligible_reps": len(eligible),
                   "calibration_reps": len(calibration), "missing_signal_reps": int((~complete).sum()),
                   "cv_reps": len(pool), "fitted_reps": len(fitting), "test_reps": len(test)},
        "excluded_ai_participants": sorted(ai_people),
        "calibration_keys": calibration[KEYS + ["participant_id"]].to_dict("records"),
        "cv": summaries, "test": source_metrics(tested), "fold_audit": audit,
        "final_training_participants": sorted(fitting.participant_id.unique().tolist()),
        "test_participants": sorted(test.participant_id.unique().tolist()),
        "caveats": [
            "Ten young UI-PRMD subjects, deliberately incorrect Kinect reps; webcam and senior transfer is unproven.",
            "Calibration order is a deterministic offline proxy, not guaranteed acquisition order; references may contain incorrect reps.",
            "Participants with at most three eligible reps supply calibration only and receive no evaluation score.",
            "Existing test data has been used in prior project experiments; this is not a new independent benchmark.",
            "No structured mistake-type labels; feature evidence cannot establish a specific correction.",
            "Probability scores are not calibrated confidence estimates. Tiny per-source test sets have high uncertainty.",
        ],
    }
    if expanded:
        report["input_sha256"]["movement_features.parquet"] = sha256(gold_run / "movement_features.parquet")
        report["caveats"].append("Features absent or constant in fitting data cannot learn a detector; replay measurements remain observations. Standing windows and phase events are kinematic proxies, not seat-off or contact measurements.")
    output.mkdir(parents=True, exist_ok=False)
    joblib.dump(model, output / "model.joblib")
    for name, frame in cv.items():
        frame.to_csv(output / f"cv-{name}.csv", index=False)
    tested.to_csv(output / "test.csv", index=False)
    (output / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    lines = [f"# Form analysis: {winner}", "", "Research candidate; threshold = 0.5.", "",
             "| Evaluation | Model | Source | Reps | Person mean BA | False alarms | Incorrect detection |",
             "|---|---|---|---:|---:|---:|---:|"]
    for role, models in (("CV", summaries), ("Test", {winner: report["test"]})):
        for name, sources in models.items():
            for source, scores in sources.items():
                values = [scores[key] for key in ("participant_mean_balanced_accuracy", "false_alarm_rate", "incorrect_detection_rate")]
                formatted = ["n/a" if v is None else f"{v:.3f}" for v in values]
                lines.append(f"| {role} | {name} | {source} | {scores['n_reps']} | " + " | ".join(formatted) + " |")
    lines.extend(["", *[f"- {note}" for note in report["caveats"]]])
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    # A complete, label-free input example for checking the separate prediction CLI.
    example_row = rows[rows.split_role == "test"].iloc[0]
    person = example_row.participant_id
    example_calibration = calibration[calibration.participant_id == person].head(3)
    columns = KEYS + list(RAW_COLUMNS) + ["participant_id", "exercise_id", "is_usable"]
    if expanded:
        columns += list(EXTRA) + ["movement_feature_version", "movement_events_json"]
    payload = {"rep": example_row[columns].to_dict(), "calibration": example_calibration[columns].to_dict("records")}
    # Pandas serializes NaN as JSON null, as required by the prediction contract.
    (output / "example-input.json").write_text(pd.Series(payload).to_json(indent=2), encoding="utf-8")
    return report
