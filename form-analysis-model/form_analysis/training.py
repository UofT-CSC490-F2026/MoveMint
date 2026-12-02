"""Participant-held-out model selection and one final evaluation of the winner."""

from dataclasses import dataclass
from datetime import datetime, timezone
import importlib.metadata
import json
from pathlib import Path

import numpy as np
import pandas as pd

from data_pipeline.shared.movement_features import FEATURES as MOVEMENT_FEATURES, VERSION

from .contracts import FORM_FEATURES, FORM_INPUT_VERSION, REQUIRED_FEATURES
from .acceptance_gate import AcceptanceGate, GateConfig
from .cohort_checks import cohort_predictions, summarize_cohorts
from .data import (
    FEATURES, KEYS, MOVEMENT_REFERENCES, RAW_COLUMNS, SHIFT_FEATURES, load_gold, prepare_references,
    relative_movement_frame,
)
from .estimators import MODEL_NAMES, fit_estimator, validate_synthetic_weight
from .evaluation import gate_diagnostics, metrics, predictions, source_metrics
from .model import FormModel
from .paths import DEFAULT_MANIFEST, DEFAULT_SYNTHETIC_PATH
from .reporting import write_training_outputs
from .storage import sha256
from .synthetic import load_synthetic, training_rows, with_real_baselines

__all__ = ["cross_validate", "eligible_rows", "fitting_rows", "metrics", "predictions", "sha256", "source_metrics", "train"]


def cross_validate(
    pool: pd.DataFrame,
    *,
    train_sources: tuple[str, ...],
    seed: int,
    features: tuple[str, ...] = FEATURES,
    synthetic: pd.DataFrame | None = None,
    synthetic_weight: float | None = None,
    fit_assumed_normal: bool = False,
    model_names: tuple[str, ...] = MODEL_NAMES,
    gate_config: GateConfig | None = None,
) -> tuple[dict[str, pd.DataFrame], list[dict]]:
    """Fit on fold-local real/synthetic reps and score only real held-out reps."""
    results = {name: [] for name in model_names}
    audit = []
    for person, validation in pool.groupby("participant_id", sort=True):
        candidates = pool[pool.participant_id != person]
        train = fitting_rows(candidates, train_sources, synthetic, fit_assumed_normal=fit_assumed_normal)
        gate = AcceptanceGate.fit(train, features, gate_config) if gate_config is not None else None
        people = sorted(train.participant_id.unique().tolist())
        audit.append({
            "validation_participant": person,
            "training_participants": people,
            "synthetic_training_reps": 0 if synthetic is None else int(train.label_source.eq("synthetic").sum()),
            "acceptance_gate": None if gate is None else gate.summary(),
        })
        for name in model_names:
            estimator = fit_estimator(name, train, seed, **_fit_options(features, synthetic_weight))
            result = predictions(estimator, validation, gate=gate)
            result["held_out_participant"] = person
            results[name].append(result)
    return {name: pd.concat(parts, ignore_index=True) for name, parts in results.items()}, audit


def _fit_options(features: tuple[str, ...], synthetic_weight: float | None) -> dict:
    options = {} if features == FEATURES else {"features": features}
    if synthetic_weight is not None:
        options["synthetic_weight"] = synthetic_weight
    return options


def eligible_rows(raw: pd.DataFrame, manifest: Path) -> tuple[pd.DataFrame, set[str]]:
    """Keep reviewed reps and cohort checks; fitting has a stricter label policy."""
    manifest_data = json.loads(manifest.read_text(encoding="utf-8"))
    ai_videos = [item["video_id"] for item in manifest_data["sources"] if item.get("ai_generated")]
    ai_hit = raw.recording_id.map(
        lambda name: any(name.startswith(f"youtube:{video}_") for video in ai_videos)
    )
    ai_people = set(raw.loc[ai_hit, "participant_id"])
    eligible = raw[raw.is_usable & ~raw.participant_id.isin(ai_people)].copy()
    # assumed_normal supports calibration and false-alarm checks, not form labels.
    reviewed = (eligible.label_source.isin(["dataset", "assumed_normal"])
                | eligible.label_reviewed.eq(True))
    return eligible[reviewed].copy(), ai_people


def fitting_rows(pool: pd.DataFrame, sources: tuple[str, ...], synthetic: pd.DataFrame | None = None,
                 *, fit_assumed_normal: bool = False) -> pd.DataFrame:
    """Cohort assumptions stay out of supervised fitting unless explicitly opted in.

    By default assumed-normal reps (KINECAL) only calibrate and measure false alarms,
    even when their source is listed. fit_assumed_normal=True fits them as correct
    examples for listed sources. An explicitly supplied synthetic file may use
    train-pool KINECAL participants either way.
    """
    candidates = pool[pool.source_dataset.isin(sources)]
    real = candidates if fit_assumed_normal else candidates[~candidates.label_source.eq("assumed_normal")]
    if synthetic is None:
        return real
    extra = training_rows(
        synthetic, participants=candidates.participant_id.unique(), sources=sources,
    )
    return pd.concat([real, extra]) if not extra.empty else real


# The 5 form features; those plus the whole movement sidecar; or those plus how far
# the feet and wrists moved from the person's reference reps (needs the sidecar).
FEATURE_SETS = ("form", "movement", "form_stance_arm")
FEATURE_SET_FEATURES = {"form": FORM_FEATURES, "movement": FORM_FEATURES + MOVEMENT_FEATURES,
                        "form_stance_arm": FORM_FEATURES + SHIFT_FEATURES}


def _input_version(feature_set: str) -> str:
    return FORM_INPUT_VERSION if feature_set == "form" else VERSION


# The app's default model (artifacts/kinecal-v4): what train.py builds with no options.
# Synthetic faults (shallow, trunk lean, asymmetry, feet wider, feet narrower, arms moved;
# from data_pipeline/synthetic.py) get 30% of the incorrect class's weight; too-fast faults are
# left out because duration is not a classifier input (the pace rule covers speed).
DEFAULT_RECIPE = {"train_sources": ("ui_prmd", "kinecal"), "fit_assumed_normal": True,
                  "model_name": "logistic", "feature_set": "form_stance_arm",
                  "selection_source": "ui_prmd", "seed": 490,
                  "synthetic_path": DEFAULT_SYNTHETIC_PATH, "synthetic_weight": 0.3}


@dataclass(frozen=True)
class PreparedTrainingData:
    raw: pd.DataFrame
    eligible: pd.DataFrame
    rows: pd.DataFrame
    calibration: pd.DataFrame
    features: tuple[str, ...]
    excluded_ai_participants: set[str]
    missing_signal_reps: int
    feature_set: str = "form"

    @property
    def expanded(self) -> bool:
        """Whether the inputs include movement-sidecar measurements."""
        return self.feature_set != "form"


def _prepare_training_data(gold_run: Path, manifest: Path, feature_set: str = "form") -> PreparedTrainingData:
    if feature_set not in FEATURE_SETS:
        raise ValueError(f"feature_set must be one of {FEATURE_SETS}")
    raw = load_gold(gold_run)
    expanded = feature_set != "form"
    if expanded and "movement_feature_version" not in raw.columns:
        raise ValueError(f"{gold_run}: the {feature_set} feature set needs movement_features.parquet in the gold run")
    features = FEATURE_SET_FEATURES[feature_set]
    eligible, ai_people = eligible_rows(raw, manifest)
    rows, calibration = prepare_references(eligible)
    # Match inference: asymmetry may be unavailable with a hidden leg.
    required = [name for name in REQUIRED_FEATURES if name in features]
    complete = np.isfinite(rows[required].to_numpy(dtype=float)).all(axis=1)
    if feature_set == "movement":
        complete &= np.isfinite(rows[list(MOVEMENT_FEATURES)].to_numpy(dtype=float)).any(axis=1)
    return PreparedTrainingData(
        raw=raw, eligible=eligible, rows=rows[complete].copy(),
        calibration=calibration, features=features,
        excluded_ai_participants=ai_people, missing_signal_reps=int((~complete).sum()),
        feature_set=feature_set,
    )


def _model_rows(prepared: PreparedTrainingData, movement_reference: str) -> pd.DataFrame:
    """Rows in the model's input space; prepared.rows stay raw for inference-path checks."""
    if movement_reference != "person_relative":
        return prepared.rows
    rows = relative_movement_frame(prepared.rows, prepared.calibration)
    if not set(prepared.features) & set(MOVEMENT_FEATURES):
        return rows  # shift features may be missing; the model imputes them
    # Match inference: at least one movement measurement must have a personal reference.
    observed = np.isfinite(rows[list(MOVEMENT_FEATURES)].to_numpy(dtype=float)).any(axis=1)
    return rows[observed].copy()


def _select_winner(summaries: dict, selection_source: str, model_names: tuple[str, ...]) -> str:
    if len(model_names) == 1:
        return model_names[0]  # chosen by the caller, not by CV

    def selection_score(name: str) -> float:
        value = summaries[name].get(selection_source, {}).get("participant_mean_balanced_accuracy")
        if value is None:
            raise ValueError(f"{selection_source}: selection needs CV participants with both labels")
        return value

    # Stable iteration favours logistic on an exact tie. Test never enters here.
    return max(model_names, key=selection_score)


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
    seed: int = DEFAULT_RECIPE["seed"],
    train_sources: tuple[str, ...] = ("ui_prmd",),
    selection_source: str = DEFAULT_RECIPE["selection_source"],
    manifest: Path = DEFAULT_MANIFEST,
    synthetic_path: Path | None = None,
    synthetic_weight: float | None = None,
    fit_assumed_normal: bool = False,
    model_name: str | None = None,
    movement_reference: str = "person_relative",
    feature_set: str = "form",
    gate_config: GateConfig | None = None,
) -> dict:
    """Train a candidate with optional training-only synthetic faults.

    Synthetic reps use real calibration and join only their participants' fitting
    folds. Validation, selection and final evaluation always use real reps.
    fit_assumed_normal fits train-pool assumed-normal reps of listed sources as
    correct examples. model_name fixes the estimator instead of selecting by CV.
    feature_set chooses the inputs explicitly: "form" (5 features), "movement"
    (those plus the movement sidecar, which the gold run must contain), or
    "form_stance_arm" (the 5 plus how far stance width and wrist position moved
    from the person's reference reps; also needs the sidecar).
    movement_reference applies to the movement set: person_relative fits and
    scores it as differences from each person's reference reps. Before anything
    is written, the result is checked against the requested options.
    gate_config enables training-fold-local range/distance support checks on
    every selected input feature; None keeps classifier-only behavior.
    """
    if output.exists():
        raise ValueError(f"{output}: refusing to overwrite an existing run")
    if model_name is not None and model_name not in MODEL_NAMES:
        raise ValueError(f"model must be one of {MODEL_NAMES}")
    model_names = MODEL_NAMES if model_name is None else (model_name,)
    if movement_reference not in MOVEMENT_REFERENCES:
        raise ValueError(f"movement_reference must be one of {MOVEMENT_REFERENCES}")
    prepared = _prepare_training_data(gold_run, manifest, feature_set)
    features = prepared.features
    expanded = prepared.expanded
    movement_reference = movement_reference if expanded else "raw"
    if feature_set == "form_stance_arm" and movement_reference != "person_relative":
        raise ValueError("form_stance_arm compares with the reference reps; it needs person_relative")
    rows = _model_rows(prepared, movement_reference)
    pool = rows[rows.split_role == "train_pool"]
    test = rows[rows.split_role == "test"]
    if pool.participant_id.nunique() < 2 or test.empty:
        raise ValueError("need at least two training-pool participants and a nonempty frozen test set")
    if not set(train_sources).issubset(set(pool.source_dataset)):
        raise ValueError("a requested training source has no eligible training reps")
    labeled = fitting_rows(pool, train_sources, fit_assumed_normal=fit_assumed_normal)
    if labeled.empty or labeled.label_correct.nunique() < 2:
        raise ValueError("training needs real form labels from both classes; assumed_normal is evaluation-only")
    synthetic_weight = validate_synthetic_weight(synthetic_weight)
    if synthetic_weight is not None and synthetic_path is None:
        raise ValueError("synthetic_weight needs synthetic_path")
    synthetic = None
    if synthetic_path is not None:
        synthetic = with_real_baselines(load_synthetic(synthetic_path), prepared.calibration)
        if movement_reference == "person_relative":
            synthetic = relative_movement_frame(synthetic, prepared.calibration)
        synthetic = synthetic[synthetic.participant_id.isin(set(pool.participant_id))]
        if synthetic.empty:
            raise ValueError(f"{synthetic_path}: no synthetic reps from training-pool participants")
    cv, audit = cross_validate(
        pool, train_sources=train_sources, seed=seed, features=features,
        synthetic=synthetic, synthetic_weight=synthetic_weight,
        fit_assumed_normal=fit_assumed_normal, model_names=model_names,
        gate_config=gate_config,
    )
    summaries = {name: source_metrics(frame) for name, frame in cv.items()}
    winner = _select_winner(summaries, selection_source, model_names)
    fitting = fitting_rows(pool, train_sources, synthetic, fit_assumed_normal=fit_assumed_normal)
    estimator = fit_estimator(winner, fitting, seed, **_fit_options(features, synthetic_weight))
    gate = AcceptanceGate.fit(fitting, features, gate_config) if gate_config is not None else None
    tested = predictions(estimator, test, gate=gate)
    model = FormModel(winner, estimator, input_features=features,
                      model_input_version=_input_version(feature_set),
                      untrained_features=tuple(name for name in features if fitting[name].nunique() < 2),
                      tree_attribution_enabled=winner == "boosted_trees", pace_checks_enabled=True,
                      movement_reference=movement_reference, acceptance_gate=gate)
    cohort_results = cohort_predictions(model, prepared.rows, prepared.calibration)
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(), "status": "research_candidate",
        "selected_model": winner, "selection_source": selection_source,
        "selection_rule": (f"fixed by caller: {model_name}" if model_name is not None else
                           "highest participant-mean CV balanced accuracy; logistic wins exact ties"),
        "train_sources": list(train_sources), "seed": seed, "threshold": 0.5,
        "feature_set": feature_set,
        "features": list(features), "model_input_version": model.model_input_version,
        "movement_reference": model.movement_reference,
        "acceptance_gate": None if gate is None else gate.summary(),
        "gate_diagnostics_cv": {name: {str(source): gate_diagnostics(group)
                                      for source, group in frame.groupby("source_dataset")}
                                for name, frame in cv.items()},
        "gate_diagnostics_test": {str(source): gate_diagnostics(group) for source, group in tested.groupby("source_dataset")},
        "classifier_only_cv": {name: source_metrics(frame.drop(columns="predicted_correct"))
                               for name, frame in cv.items()},
        "classifier_only_test": source_metrics(tested.drop(columns="predicted_correct")),
        "tree_attribution_enabled": model.tree_attribution_enabled,
        "pace_policy": "duration excluded from the form classifier; separate too-fast reference rule; no too-slow flag",
        "pace_minimum_duration_ratio": model.pace_minimum_duration_ratio,
        "label_policy": ("dataset/reviewed labels, plus train-pool assumed_normal reps of listed sources as correct examples; "
                         "test assumed_normal reps only for calibration and cohort flag-rate checks"
                         if fit_assumed_normal else
                         "dataset/reviewed labels for supervised fitting; assumed_normal only for calibration and cohort flag-rate checks"),
        "fit_assumed_normal": fit_assumed_normal,
        "cohort_checks": summarize_cohorts(cohort_results),
        "feature_coverage_training": {name: {"observed_reps": int(fitting[name].notna().sum()),
            "total_reps": len(fitting), "distinct_values": int(fitting[name].nunique())} for name in features}, "feature_set_version": "fs_v1", "split_version": "split_v1",
        "calibration_policy": "first 3 correct usable eligible reps per participant in recording_id, rep_index order (topped up with the earliest other reps if fewer); excluded from fitting and scoring",
        "gold_run": str(gold_run.resolve()),
        "input_sha256": {name: sha256(gold_run / name) for name in
                         ("rep_features.parquet", "participant_splits.parquet")},
        "manifest_sha256": sha256(manifest),
        "versions": {name: importlib.metadata.version(name) for name in
                     ("numpy", "pandas", "scipy", "scikit-learn", "pyarrow", "joblib")},
        "counts": {"input_reps": len(prepared.raw), "eligible_reps": len(prepared.eligible),
                   "calibration_reps": len(prepared.calibration), "missing_signal_reps": prepared.missing_signal_reps,
                   "cv_reps": len(pool), "fitted_reps": len(fitting), "test_reps": len(test),
                   "synthetic_fitted_reps": int(fitting.label_source.eq("synthetic").sum()),
                   "fitted_reps_by_source": {str(name): int(count) for name, count in
                                             fitting.source_dataset.value_counts().sort_index().items()}},
        "synthetic_training": None if synthetic_path is None else {
            "path": str(synthetic_path), "sha256": sha256(synthetic_path),
            "faults": sorted(synthetic.synthetic_fault.unique().tolist()),
            "synthetic_weight": synthetic_weight,
            "policy": "training-pool people only; baselines from real calibration; added inside each fold's fit; never scored",
        },
        "excluded_ai_participants": sorted(prepared.excluded_ai_participants),
        "calibration_keys": prepared.calibration[KEYS + ["participant_id"]].to_dict("records"),
        "cv": summaries, "test": source_metrics(tested), "fold_audit": audit,
        "final_training_participants": sorted(fitting.participant_id.unique().tolist()),
        "test_participants": sorted(test.participant_id.unique().tolist()),
        "caveats": [
            "Acceptance-gate defaults are prototype tolerances, not validated safety guarantees. Gate metrics describe referrals before heuristic resolution, not confirmed form errors. Test data never calibrates the gate.",
            "Ten young UI-PRMD subjects, deliberately incorrect Kinect reps; webcam and senior transfer is unproven.",
            "References are chosen from labels as a stand-in for the clinician-approved setup session; in the app a clinician approves the three reference reps, which is not a verified form label.",
            "Participants with at most three eligible reps supply calibration only and receive no evaluation score.",
            "Existing test data has been used in prior project experiments; this is not a new independent benchmark.",
            "No structured mistake-type labels; feature evidence cannot establish a specific correction.",
            "Probability scores are not calibrated confidence estimates. Tiny per-source test sets have high uncertainty.",
            "KINECAL has no form labels: its false-alarm rates are cohort-assumption proxies, not verified errors. Healthy-adult/non-faller and faller datasets are reported separately; the cohort is not exclusively seniors.",
            "The separate too-fast rule uses a prototype relative-duration tolerance, not a clinically validated speed target; longer duration alone never triggers it.",
        ],
    }
    if expanded:
        report["input_sha256"]["movement_features.parquet"] = sha256(gold_run / "movement_features.parquet")
        report["caveats"].append("Features absent or constant in fitting data cannot learn a detector; replay measurements remain observations. Standing windows and phase events are kinematic proxies, not seat-off or contact measurements.")
    check_recipe(report, train_sources=train_sources, fit_assumed_normal=fit_assumed_normal,
                 model_name=model_name, feature_set=feature_set,
                 synthetic_path=synthetic_path, synthetic_weight=synthetic_weight)
    write_training_outputs(
        output, model=model, report=report, cross_validation=cv,
        tested=tested, example=_prediction_example(prepared),
        cohort_results=cohort_results,
    )
    return report


def check_recipe(report: dict, *, train_sources, fit_assumed_normal: bool,
                 model_name: str | None, feature_set: str,
                 synthetic_path: Path | None = None, synthetic_weight: float | None = None) -> None:
    """Refuse to save a model that does not match the options it was trained with.

    This catches silent drift, for example a listed source that contributed no
    fitted reps, or a feature set that differs from the one requested.
    """
    expected = FEATURE_SET_FEATURES[feature_set]
    problems = []
    if report["features"] != list(expected):
        problems.append(f"features are not the {feature_set} set ({len(report['features'])} vs {len(expected)})")
    if report["model_input_version"] != _input_version(feature_set):
        problems.append(f"model_input_version {report['model_input_version']!r} does not match {feature_set}")
    if model_name is not None and report["selected_model"] != model_name:
        problems.append(f"selected {report['selected_model']} instead of {model_name}")
    if report["fit_assumed_normal"] != fit_assumed_normal:
        problems.append("fit_assumed_normal differs from the request")
    fitted = report["counts"]["fitted_reps_by_source"]
    missing = [source for source in train_sources if not fitted.get(source)]
    if missing:
        hint = "" if fit_assumed_normal else " (assumed-normal sources such as KINECAL need fit_assumed_normal)"
        problems.append(f"no fitted reps from {', '.join(missing)}{hint}")
    used = report.get("synthetic_training")
    if synthetic_path is None and used is not None:
        problems.append("synthetic reps were fitted but none were requested")
    if synthetic_path is not None:
        if used is None or not report["counts"].get("synthetic_fitted_reps"):
            problems.append("synthetic faults were requested but none were fitted")
        elif used.get("synthetic_weight") != synthetic_weight:
            problems.append(f"synthetic_weight {used.get('synthetic_weight')} differs from {synthetic_weight}")
    if problems:
        raise ValueError("trained model does not match the requested options: " + "; ".join(problems))
