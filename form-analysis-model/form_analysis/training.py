"""Participant-held-out model selection and one final evaluation of the winner."""

from dataclasses import dataclass
from datetime import datetime, timezone
import importlib.metadata
import json
from pathlib import Path

import numpy as np
import pandas as pd

from a2.pipelines.shared.movement_features import FEATURES as MOVEMENT_FEATURES, VERSION

from .contracts import LEGACY_INPUT_VERSION, REQUIRED_FEATURES
from .data import FEATURES, KEYS, RAW_COLUMNS, load_gold, prepare_references
from .estimators import MODEL_NAMES, fit_estimator
from .evaluation import metrics, predictions, source_metrics
from .model import FormModel
from .paths import DEFAULT_MANIFEST
from .reporting import write_training_outputs
from .storage import sha256

__all__ = ["cross_validate", "metrics", "predictions", "sha256", "source_metrics", "train"]


def cross_validate(
    pool: pd.DataFrame,
    *,
    train_sources: tuple[str, ...],
    seed: int,
    features: tuple[str, ...] = FEATURES,
) -> tuple[dict[str, pd.DataFrame], list[dict]]:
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


@dataclass(frozen=True)
class PreparedTrainingData:
    raw: pd.DataFrame
    eligible: pd.DataFrame
    rows: pd.DataFrame
    calibration: pd.DataFrame
    features: tuple[str, ...]
    excluded_ai_participants: set[str]
    missing_signal_reps: int

    @property
    def expanded(self) -> bool:
        return len(self.features) > len(FEATURES)


def _prepare_training_data(gold_run: Path, manifest: Path) -> PreparedTrainingData:
    raw = load_gold(gold_run)
    expanded = "movement_feature_version" in raw.columns
    features = FEATURES + MOVEMENT_FEATURES if expanded else FEATURES
    manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
    ai_videos = [item["video_id"] for item in manifest_data["sources"] if item.get("ai_generated")]
    ai_hit = raw.recording_id.map(
        lambda name: any(name.startswith(f"youtube:{video}_") for video in ai_videos)
    )
    ai_people = set(raw.loc[ai_hit, "participant_id"])
    eligible = raw[raw.is_usable & ~raw.participant_id.isin(ai_people)].copy()
    # Dataset labels are supplied by UI-PRMD; web/manual labels require review.
    reviewed = eligible.label_source.eq("dataset") | eligible.label_reviewed.eq(True)
    eligible = eligible[reviewed].copy()
    rows, calibration = prepare_references(eligible)
    # Match inference: asymmetry may be unavailable with a hidden leg.
    complete = np.isfinite(rows[list(REQUIRED_FEATURES)].to_numpy(dtype=float)).all(axis=1)
    if expanded:
        complete &= np.isfinite(rows[list(MOVEMENT_FEATURES)].to_numpy(dtype=float)).any(axis=1)
    return PreparedTrainingData(
        raw=raw, eligible=eligible, rows=rows[complete].copy(),
        calibration=calibration, features=features,
        excluded_ai_participants=ai_people, missing_signal_reps=int((~complete).sum()),
    )


def _select_winner(summaries: dict, selection_source: str) -> str:
    def selection_score(name: str) -> float:
        value = summaries[name].get(selection_source, {}).get("participant_mean_balanced_accuracy")
        if value is None:
            raise ValueError(f"{selection_source}: selection needs CV participants with both labels")
        return value

    # Stable iteration favours logistic on an exact tie. Test never enters here.
    return max(MODEL_NAMES, key=selection_score)


def _prediction_example(prepared: PreparedTrainingData) -> dict:
    row = prepared.rows[prepared.rows.split_role == "test"].iloc[0]
    calibration = prepared.calibration
    references = calibration[calibration.participant_id == row.participant_id].head(3)
    columns = KEYS + list(RAW_COLUMNS) + ["participant_id", "exercise_id", "is_usable"]
    if prepared.expanded:
        columns += list(MOVEMENT_FEATURES) + ["movement_feature_version", "movement_events_json"]
    return {"rep": row[columns].to_dict(), "calibration": references[columns].to_dict("records")}


def train(
    gold_run: Path,
    output: Path,
    *,
    seed: int = 490,
    train_sources: tuple[str, ...] = ("ui_prmd",),
    selection_source: str = "ui_prmd",
    manifest: Path = DEFAULT_MANIFEST,
) -> dict:
    """Write an immutable candidate model, split audit, real-rep predictions and report."""
    if output.exists():
        raise ValueError(f"{output}: refusing to overwrite an existing run")
    prepared = _prepare_training_data(gold_run, manifest)
    features = prepared.features
    expanded = prepared.expanded
    pool = prepared.rows[prepared.rows.split_role == "train_pool"]
    test = prepared.rows[prepared.rows.split_role == "test"]
    if pool.participant_id.nunique() < 2 or test.empty:
        raise ValueError("need at least two training-pool participants and a nonempty frozen test set")
    if not set(train_sources).issubset(set(pool.source_dataset)):
        raise ValueError("a requested training source has no eligible training reps")
    cv, audit = cross_validate(pool, train_sources=train_sources, seed=seed, features=features)
    summaries = {name: source_metrics(frame) for name, frame in cv.items()}
    winner = _select_winner(summaries, selection_source)
    fitting = pool[pool.source_dataset.isin(train_sources)]
    estimator = fit_estimator(winner, fitting, seed, features=features)
    tested = predictions(estimator, test)
    model = FormModel(winner, estimator, input_features=features,
                      model_input_version=VERSION if expanded else LEGACY_INPUT_VERSION,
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
        "counts": {"input_reps": len(prepared.raw), "eligible_reps": len(prepared.eligible),
                   "calibration_reps": len(prepared.calibration), "missing_signal_reps": prepared.missing_signal_reps,
                   "cv_reps": len(pool), "fitted_reps": len(fitting), "test_reps": len(test)},
        "excluded_ai_participants": sorted(prepared.excluded_ai_participants),
        "calibration_keys": prepared.calibration[KEYS + ["participant_id"]].to_dict("records"),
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
    write_training_outputs(
        output, model=model, report=report, cross_validation=cv,
        tested=tested, example=_prediction_example(prepared),
    )
    return report
