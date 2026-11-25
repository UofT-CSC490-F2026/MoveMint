"""Leave-one-participant-out CV and a single final test for the sit-to-stand model ladder.

What is fitted, weighted, selected and saved comes from an experiment config
(``a2/models/experiment.py``, files in ``a2/models/configs/``). The default pools UI-PRMD and
the senior YouTube videos on person-relative features, weights every person equally, reports
every metric per source, and saves the selected model to ``a2/models/registry/``. Test
participants never reach a fitting call or a threshold.

A5 depth-test map: a5/tests/test_a5_training_depth.py. Each named test asserts
an observable contract (not merely that a code path executes):
  threshold_empty / threshold_ties / threshold_extremes: empty fallback, ties
    and inclusive budget boundaries prevent excess false alarms;
  threshold_invalid_budget / threshold_invalid_probabilities: reject invalid
    configuration and nonfinite or non-vector scores before calibrating;
  weights_disabled / weights_balance / weights_renormalize / weights_respect:
    preserve legacy fitting and prevent prolific participants dominating;
  selection_ties / selection_enforces / selection_all_fail / selection_missing:
    deterministic selection, active safety limits and explicit fallbacks;
  selection_empty_eligible: configuration errors must not become IndexError;
  training_never_fits: participant-disjoint folds and immutable caller input;
  threshold_calibration_excludes: neither held-out nor test scores tune a fold;
  training_fixed / training_unknown_source / training_invalid_partition:
    valid no-test runs and rejection before any fit of malformed partitions;
  write_outputs_refuses_overwrite: no partial publication on a name collision;
  report_renders: the resulting evidence remains readable and complete.
Full test function names and the rationale for each group are in a5/report.tex.
"""

# Part Four source links (relative to this module), including why each matters:
# [Empty calibration](../../a5/tests/test_a5_training_depth.py#L54): documented fallback.
# [Tied scores](../../a5/tests/test_a5_training_depth.py#L58): strict false-alarm budget.
# [Budget endpoints](../../a5/tests/test_a5_training_depth.py#L66): zero/all budget.
# [Invalid budgets](../../a5/tests/test_a5_training_depth.py#L71): reject NaN/inf/out-of-range.
# [Invalid scores](../../a5/tests/test_a5_training_depth.py#L77): reject bad vectors.
# [Participant weights](../../a5/tests/test_a5_training_depth.py#L86): unequal rep counts.
# [Source shares](../../a5/tests/test_a5_training_depth.py#L103): honor explicit weighting.
# [Selection ties](../../a5/tests/test_a5_training_depth.py#L110): stable tie breaking.
# [False-alarm limit](../../a5/tests/test_a5_training_depth.py#L116): filter before ranking.
# [No eligible model](../../a5/tests/test_a5_training_depth.py#L140): actionable rejection.
# [Fitting isolation](../../a5/tests/test_a5_training_depth.py#L146): no held-out/test leakage.
# [Threshold isolation](../../a5/tests/test_a5_training_depth.py#L160): no scoring leakage.
# [Bad partitions](../../a5/tests/test_a5_training_depth.py#L193): reject before fitting.
# [No overwrite](../../a5/tests/test_a5_training_depth.py#L206): no partial publication.
# [Fold representations](../../a5/tests/test_a5_training_depth.py#L227): preserve isolation for numeric strings.

import argparse
from dataclasses import dataclass, replace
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

from .evaluate import METRICS, false_alarm_check, pooled_rates, summarise
from .experiment import Experiment, ai_generated_participants, load_experiment
from .fitted import FittedModel
from .one_class import ONE_CLASS_FEATURES, PersonDistanceModel
from .reference import apply_reference
from .rules import RAW_RULE_FEATURES, RELATIVE_ONLY_RULE_FEATURES, RELATIVE_RULE_FEATURES, RulesModel


LOGGER = logging.getLogger("movemint.models")
REPORTS_DIR = PROJECT_ROOT / "a2/models/reports"
RAW_FEATURES = (
    "rep_duration_ms", "rise_duration_ms", "rise_frac", "knee_angle_min_deg", "knee_angle_max_deg",
    "knee_rom_deg", "knee_peak_velocity_dps", "hip_angle_min_deg", "hip_angle_max_deg", "hip_rom_deg",
    "trunk_lean_max_deg", "pelvis_rise_m", "knee_asymmetry_mean_deg", "knee_asymmetry_max_deg", "jerk_norm",
)
RELATIVE_FEATURES = ("knee_rom_ratio_to_baseline", "rep_duration_ratio_to_baseline", "knee_peak_velocity_norm",
                     "knee_rom_pct_of_person_max", "trunk_lean_delta_deg", "knee_asymmetry_delta_deg")
FEATURE_SETS = {
    "raw": RAW_FEATURES,
    "relative": RAW_FEATURES + RELATIVE_FEATURES,
    # Person-relative only: no absolute angle, speed or lean, so camera tilt, sensor and age
    # differences that are constant within a person cancel out (a2/CLAUDE.md Phase 2 Step 11).
    "relative_only": RELATIVE_FEATURES,
}
RULE_FEATURES = {"raw": RAW_RULE_FEATURES, "relative": RELATIVE_RULE_FEATURES,
                 "relative_only": RELATIVE_ONLY_RULE_FEATURES}


@dataclass(frozen=True)
class ModelSpec:
    """How the ladder treats one model. Adding a model = one fit branch + one entry here."""
    feature_sets: tuple | None = None  # None = every feature set
    calibrated: bool = False  # has a free probability threshold the threshold policy may move
    uses_weights: bool = True
    complexity: int = 0  # selection tie-break: simpler first


MODELS = {
    "rules_v1": ModelSpec(complexity=0),
    # Fit on correct reps only, so per-rep weights don't apply; reads person-relative features only.
    "person_distance": ModelSpec(feature_sets=("relative_only",), uses_weights=False, complexity=1),
    "logreg": ModelSpec(calibrated=True, complexity=2),
    "lightgbm": ModelSpec(calibrated=True, complexity=3),
}
MODEL_NAMES = tuple(MODELS)
CALIBRATED_MODELS = tuple(name for name, spec in MODELS.items() if spec.calibrated)
CAVEATS = (
    "UI-PRMD: 10 healthy young subjects; incorrect reps were performed deliberately.",
    "Senior YouTube reps come from few videos and hand-cut rep times (whole seconds), so senior "
    "numbers move a lot with one rep.",
    "Relative features assume the person's reference (calibration) reps are done correctly.",
    "Training data is Kinect (UI-PRMD) and webcam (YouTube); deployment is MediaPipe on laptop webcams.",
)


def model_combos(experiment=None):
    """(model_name, feature_set) pairs in report order."""
    feature_sets = FEATURE_SETS if experiment is None else experiment.feature_sets
    models = MODEL_NAMES if experiment is None else experiment.models
    return [(name, feature_set) for feature_set in feature_sets for name in models
            if MODELS[name].feature_sets is None or feature_set in MODELS[name].feature_sets]


def calibrate_threshold(proba_correct, target_false_alarm):
    """Lowest threshold that flags at most target_false_alarm of these correct reps."""
    if not np.isfinite(target_false_alarm) or not 0 <= target_false_alarm <= 1:
        raise ValueError("target_false_alarm must be finite and in [0, 1]")
    values = np.asarray(proba_correct, dtype=float)
    if values.ndim != 1 or not np.isfinite(values).all() or np.any((values < 0) | (values > 1)):
        raise ValueError("probabilities must be a finite one-dimensional array in [0, 1]")
    values = np.sort(values)
    if len(values) == 0:
        return 0.5
    return float(values[min(int(np.floor(target_false_alarm * len(values))), len(values) - 1)])


def sample_weights(frame, *, person_weighting=True, source_shares=None):
    """Per-rep training weights, mean 1; None when neither option is on (v1 behaviour).

    1. person_weighting: each rep counts 1 / (reps of its participant), so a 20-rep participant
       and a 2-rep video weigh the same.
    2. Within each source, correct and incorrect reps get equal total weight (when both exist).
    3. source_shares: each listed source gets that share of the total; unlisted sources split the
       rest equally. Shares are renormalised over the sources present in this frame.
    """
    if not person_weighting and not source_shares:
        return None
    weights = np.ones(len(frame))
    if person_weighting:
        weights = 1.0 / frame.groupby("participant_id")["participant_id"].transform("size").to_numpy(dtype=float)
    sources, y = frame["source_dataset"].to_numpy(), frame["y"].to_numpy()
    present = sorted(set(sources))
    for source in present:
        in_source = sources == source
        if len(set(y[in_source])) > 1:
            total = weights[in_source].sum()
            for label in (0, 1):
                mask = in_source & (y == label)
                weights[mask] *= 0.5 * total / weights[mask].sum()
    listed = {s: v for s, v in (source_shares or {}).items() if s in present}
    rest = [s for s in present if s not in listed]
    shares = dict(listed)
    if source_shares:
        shares.update({s: (1 - sum(listed.values())) / len(rest) for s in rest})
    else:
        shares = {s: float(weights[sources == s].sum()) for s in present}
    total = sum(shares.values())
    for source in present:
        mask = sources == source
        weights[mask] *= (shares[source] / total) / weights[mask].sum()
    return weights * len(weights) / weights.sum()


def fit_model(name, train, columns, rule_features, seed, weights=None):
    """Fit one model on train rows only; every fitted parameter comes from these rows.

    weights: per-rep sample weights from sample_weights (None = unweighted, with balanced
    class weights for logreg as in v1).
    """
    X, y = train[list(columns)].astype(float), train["y"].to_numpy(dtype=int)
    if name == "rules_v1":
        model = RulesModel(rule_features).fit(train, y, sample_weight=weights)
        return FittedModel(name, rule_features, model, RulesModel.threshold)
    if name == "person_distance":
        model = PersonDistanceModel(ONE_CLASS_FEATURES).fit(train, y)
        return FittedModel(name, ONE_CLASS_FEATURES, model, model.threshold)
    if name == "logreg":
        from sklearn.impute import SimpleImputer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import StandardScaler

        # Weights from sample_weights are already class-balanced, so class_weight is only for v1.
        estimator = Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler()),
                              ("model", LogisticRegression(C=1.0, max_iter=1000,
                                                           class_weight="balanced" if weights is None else None))])
        fit_params = {} if weights is None else {"model__sample_weight": weights}
        return FittedModel(name, columns, estimator.fit(X, y, **fit_params), 0.5)
    if name == "lightgbm":
        from lightgbm import LGBMClassifier

        estimator = LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=7, min_child_samples=10,
                                   reg_lambda=1.0, random_state=seed, verbose=-1)
        return FittedModel(name, columns, estimator.fit(X, y, sample_weight=weights), 0.5)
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


def _prediction_rows(name, frame, proba, threshold, run_id, eval_role, combo_versions):
    rows = []
    for (_, rep), p in zip(frame.iterrows(), proba):
        rows.append({
            "run_id": run_id, "recording_id": rep["recording_id"], "rep_index": int(rep["rep_index"]),
            "participant_id": rep["participant_id"], "eval_role": eval_role,
            "cv_fold": None if pd.isna(rep["cv_fold"]) else int(rep["cv_fold"]),
            "model_name": name, "predicted_proba_correct": float(p),
            "predicted_correct": bool(p >= threshold), "threshold": float(threshold),
            **combo_versions,
        })
    return rows


def _proba(model, frame):
    return np.clip(model.predict_proba_correct(frame), 0.0, 1.0)


def _correct_reps(frame, source):
    """Correct reps of one source (None = every source)."""
    keep = frame["y"] == 1
    if source is not None:
        keep &= frame["source_dataset"] == source
    return keep.to_numpy()


def threshold_plan(experiment, pool):
    """Resolve the threshold policy against the training pool: active or not, and why."""
    policy = dict(experiment.threshold)
    plan = {**policy, "active": False, "n_correct_reps": None, "note": None}
    if policy["policy"] == "target_false_alarm":
        n = int(_correct_reps(pool, policy.get("source")).sum())
        plan["n_correct_reps"] = n
        if n >= policy.get("min_correct_reps", 0):
            plan["active"] = True
        else:
            plan["note"] = (f"inactive: {n} correct {policy.get('source') or 'train_pool'} reps, needs "
                            f"{policy['min_correct_reps']}; fixed threshold {policy['value']} used")
    return plan


def _cv_groups(cv, ai_participants):
    """Per-source CV groups, plus each source without its AI-generated participants."""
    groups = {}
    for source, group in cv.groupby("source_dataset", sort=True):
        groups[source] = group
        ai = set(group["participant_id"]) & ai_participants
        if ai and len(ai) < group["participant_id"].nunique():
            groups[f"{source}_excl_ai"] = group[~group["participant_id"].isin(ai)]
    return groups


def cv_by_source(cv_frame, ai_participants=frozenset()):
    """Per-source CV metrics: per-participant mean ± std (participants with both labels) and pooled rates."""
    out = {}
    for name, group in _cv_groups(cv_frame, set(ai_participants)).items():
        summary, _ = summarise(group)
        out[name] = {**pooled_rates(group), **{m: summary[m] for m in METRICS}}
    return out


def select_combo(combos, experiment, pool):
    """Pick the release combo by experiment.selection; returns (combo, explanation)."""
    rule = experiment.selection
    eligible_sets = rule.get("eligible_feature_sets") or list(experiment.feature_sets)
    eligible = [c for c in combos if c["feature_set"] in eligible_sets]
    if not eligible:
        raise ValueError("no eligible model/feature-set combinations to select")
    source = rule.get("metric_source")
    notes = []
    if source and not any(source in c["cv_by_source"] for c in eligible):
        notes.append(f"no {source} CV participants; ranked on all CV participants")
        source = None

    def score(combo):
        return combo["cv_by_source"][source]["balanced_accuracy"] if source else combo["cv"]["balanced_accuracy"]

    fa_source = rule.get("false_alarm_source")
    n_correct = int(_correct_reps(pool, fa_source).sum()) if fa_source else 0
    fa_active = bool(fa_source) and n_correct >= rule.get("min_correct_reps", 0)
    candidates = eligible
    if fa_source and not fa_active:
        notes.append(f"false-alarm limit inactive: {n_correct} correct {fa_source} CV reps, needs "
                     f"{rule['min_correct_reps']}")
    if fa_active:
        passing = [c for c in eligible
                   if (c["cv_by_source"].get(fa_source, {}).get("false_alarm_rate") or 0) <= rule["max_false_alarm"]]
        if passing:
            candidates = passing
        else:
            notes.append(f"no eligible combo kept {fa_source} CV false alarms at or below "
                         f"{rule['max_false_alarm']}; ranked all eligible combos")
    ranked = sorted(candidates, key=lambda c: (-(score(c)["mean"] or 0), score(c)["std"] or 0,
                                               MODELS[c["model_name"]].complexity))
    explanation = {
        "ranked_on": f"mean CV balanced accuracy over {source or 'all'} participants",
        "eligible_feature_sets": list(eligible_sets),
        "false_alarm_rule": {"source": fa_source, "max_false_alarm": rule.get("max_false_alarm"),
                             "min_correct_reps": rule.get("min_correct_reps"), "n_correct_reps": n_correct,
                             "active": fa_active},
        "ranking": [{"run_id": c["run_id"], "mean": score(c)["mean"], "std": score(c)["std"]} for c in ranked],
        "notes": notes,
    }
    return ranked[0], explanation


def run_training(data, *, experiment=None, seed=None, train_datasets=None, timestamp=None, fit=None,
                 target_false_alarm=None, fitted_out=None):
    """Return (prediction rows, report dict) for all model x feature-set combos of an experiment.

    experiment: an Experiment (default: the senior-pooled defaults). seed / train_datasets /
    target_false_alarm override it (target_false_alarm calibrates on every correct train_pool rep,
    the v1 option). Thresholds come from out-of-fold predictions only: CV fold k uses the other
    folds, the final model uses all of them. Test reps never influence a threshold.
    fitted_out: optional dict, filled with run_id -> final FittedModel.
    """
    experiment = experiment or Experiment()
    if seed is not None:
        experiment = replace(experiment, seed=seed)
    if train_datasets:
        experiment = replace(experiment, train_datasets=tuple(train_datasets))
    if target_false_alarm is not None:
        experiment = replace(experiment, threshold={"policy": "target_false_alarm", "target": target_false_alarm,
                                                    "source": None, "min_correct_reps": 0, "value": 0.5})
    experiment.validate(FEATURE_SETS, MODELS)
    fit = fit_model if fit is None else fit
    timestamp = timestamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    ai_participants = ai_generated_participants(data)
    excluded = set(experiment.exclude_participants) | (ai_participants if experiment.exclude_ai_generated else set())
    data = apply_reference(data[~data["participant_id"].isin(excluded)], experiment.reference)
    if data.empty:
        raise ValueError("training data is empty after participant exclusions")
    if (data.groupby("participant_id")["split_role"].nunique() > 1).any():
        raise ValueError("a participant cannot appear in both train_pool and test")
    pool = data[data["split_role"] == "train_pool"]
    if pool.empty:
        raise ValueError("train_pool must contain participants")
    folds_numeric = pd.to_numeric(pool["cv_fold"], errors="coerce").to_numpy(dtype=float)
    if (not np.isfinite(folds_numeric).all() or np.any(folds_numeric < 0)
            or np.any(folds_numeric != np.floor(folds_numeric))):
        raise ValueError("every train_pool row must have a nonnegative integer cv_fold")
    if (pool["cv_fold"].nunique() < 2
            or (pool.groupby("cv_fold")["participant_id"].nunique() != 1).any()
            or (pool.groupby("participant_id")["cv_fold"].nunique() != 1).any()):
        raise ValueError("leave-one-participant-out CV needs at least two disjoint participant folds")
    available = sorted(pool["source_dataset"].unique())
    train_datasets = available if not experiment.train_datasets else sorted(experiment.train_datasets)
    unknown = set(train_datasets) - set(available)
    if unknown:
        raise ValueError(f"train datasets without train_pool participants: {sorted(unknown)}")
    # Every train_pool participant is a CV fold; only train_datasets rows are fitted on. A source
    # left out of training is still scored in CV by fold models that never saw it.
    pool = pool.copy()
    # Compare validated numeric fold values with integer fold IDs consistently,
    # including when a caller's DataFrame came from string-valued CSV data.
    pool["cv_fold"] = folds_numeric.astype(np.int64)
    test = data[data["split_role"] == "test"].copy()
    extra = []
    if experiment.source_onehot and len(train_datasets) > 1:
        for dataset in train_datasets:
            column = f"source_is_{dataset}"
            pool[column] = (pool["source_dataset"] == dataset).astype(float)
            test[column] = (test["source_dataset"] == dataset).astype(float)
            extra.append(column)
    gold_run_id = str(data["gold_run_id"].iloc[0])
    versions = {"feature_set_version": str(data["feature_set_version"].iloc[0]),
                "split_version": SPLIT_VERSION, "gold_run_id": gold_run_id}
    fit_pool = pool[pool["source_dataset"].isin(train_datasets)]
    if fit_pool["participant_id"].nunique() < 2:
        raise ValueError("fitting sources need at least two train_pool participants for held-out folds")
    plan = threshold_plan(experiment, pool)

    def weights_for(frame, name):
        if not MODELS[name].uses_weights:
            return None
        return sample_weights(frame, person_weighting=experiment.person_weighting,
                              source_shares=experiment.source_shares)

    rows, reports = [], []
    folds = sorted(int(fold) for fold in pool["cv_fold"].dropna().unique())
    for name, feature_set in model_combos(experiment):
        columns = tuple(FEATURE_SETS[feature_set]) + tuple(extra)
        run_id = f"{name}-{feature_set}-{timestamp}"
        oof = []
        for fold in folds:
            train, held_out = fit_pool[fit_pool["cv_fold"] != fold], pool[pool["cv_fold"] == fold]
            model = fit(name, train, columns, RULE_FEATURES[feature_set], experiment.seed,
                        weights=weights_for(train, name))
            oof.append((fold, held_out, _proba(model, held_out), model.threshold))
        final = fit(name, fit_pool, columns, RULE_FEATURES[feature_set], experiment.seed,
                    weights=weights_for(fit_pool, name))
        thresholds = {fold: threshold for fold, _, _, threshold in oof}
        calibration = None
        if MODELS[name].calibrated:
            if plan["active"]:
                def correct_proba(exclude=None):
                    return np.concatenate([proba[_correct_reps(held, plan["source"])] for fold, held, proba, _ in oof
                                           if fold != exclude] or [np.array([])])
                thresholds = {fold: calibrate_threshold(correct_proba(fold), plan["target"]) for fold in folds}
                final.threshold = calibrate_threshold(correct_proba(), plan["target"])
                calibration = {"target_false_alarm": plan["target"], "source": plan["source"],
                               "test_threshold": final.threshold,
                               "cv_thresholds": {str(fold): t for fold, t in thresholds.items()}}
            elif plan["policy"] in ("fixed", "target_false_alarm") and plan["value"] != 0.5:
                thresholds = dict.fromkeys(folds, plan["value"])
                final.threshold = plan["value"]
        cv_rows = []
        for fold, held_out, proba, _ in oof:
            cv_rows += _prediction_rows(name, held_out, proba, thresholds[fold], run_id, "cv_validation", versions)
        test_rows = (_prediction_rows(name, test, _proba(final, test), final.threshold, run_id, "test", versions)
                     if len(test) else [])
        rows += cv_rows + test_rows
        reports.append(_combo_report(name, feature_set, run_id, cv_rows, test_rows, data, final, calibration,
                                     ai_participants))
        if fitted_out is not None:
            fitted_out[run_id] = final
        LOGGER.info("%s: CV balanced accuracy %s", run_id, _format(reports[-1]["cv"]["balanced_accuracy"]))
    selected, selection = select_combo(reports, experiment, pool)
    pool_weights = sample_weights(fit_pool, person_weighting=experiment.person_weighting,
                                  source_shares=experiment.source_shares)
    report = {
        "timestamp": timestamp, "seed": experiment.seed, "train_datasets": train_datasets,
        "experiment": experiment.to_dict(),
        "selected": {"model_name": selected["model_name"], "feature_set": selected["feature_set"],
                     "run_id": selected["run_id"]},
        "selection": selection,
        "threshold_policy": plan,
        "versions": {**versions, "baseline_version": BASELINE_VERSION},
        "n_reps": {"train_pool": int(len(pool)), "fitted": int(len(fit_pool)), "test": int(len(test))},
        "train_pool": {source: {"participants": int(g["participant_id"].nunique()), "reps": int(len(g)),
                                "correct": int((g["y"] == 1).sum()), "incorrect": int((g["y"] == 0).sum()),
                                "trained_on": source in train_datasets,
                                "weight_share": None if pool_weights is None or source not in train_datasets else
                                float(pool_weights[(fit_pool["source_dataset"] == source).to_numpy()].sum()
                                      / pool_weights.sum())}
                       for source, g in pool.groupby("source_dataset", sort=True)},
        "reference": {"method": experiment.reference,
                      "scopes": {role: {k: int(v) for k, v in frame["reference_scope"].value_counts().items()}
                                 for role, frame in (("train_pool", pool), ("test", test)) if len(frame)}},
        "ai_generated_participants": sorted(ai_participants),
        "excluded_participants": sorted(excluded),
        "target_false_alarm": plan["target"] if plan["active"] else None,
        "combos": reports, "caveats": list(CAVEATS),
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
    return {"false_alarm_check": false_alarm_check(group),
            "by_participant": {pid: false_alarm_check(rows) for pid, rows in group.groupby("participant_id", sort=True)}}


def _combo_report(name, feature_set, run_id, cv_rows, test_rows, data, model, calibration=None,
                  ai_participants=frozenset()):
    cv_frame = _labels(cv_rows, data)
    cv_summary, cv_per_participant = summarise(cv_frame)
    test = {}
    test_frame = _labels(test_rows, data)
    for dataset, group in (test_frame.groupby("source_dataset") if len(test_frame) else ()):
        entry = {"sensor": str(group["sensor"].iloc[0]), **_test_entry(group)}
        # Per camera view, never pooled across datasets (one model is trained on all views).
        entry["by_camera_view"] = {view: {"n_reps": int(len(rows)), **_test_entry(rows)}
                                   for view, rows in group.groupby("camera_view", sort=True)}
        test[dataset] = entry
    return {"model_name": name, "feature_set": feature_set, "run_id": run_id, "threshold": float(model.threshold),
            "threshold_calibration": calibration, "cv": cv_summary,
            "cv_by_source": cv_by_source(cv_frame, ai_participants),
            "cv_per_participant": cv_per_participant, "test": test, "explanation": model.explanation()}


def _format(metric):
    if metric is None or metric.get("mean") is None:
        return "n/a"
    return f"{metric['mean']:.3f} ± {metric['std']:.3f}"


def _rate(value, n=None):
    if value is None:
        return "n/a"
    return f"{value:.2f}" + ("" if n is None else f" ({n})")


def render_markdown(report):
    selection = report.get("selection", {})
    plan = report.get("threshold_policy") or {}
    experiment = report.get("experiment", {})
    lines = [f"# Sit-to-stand model report {report['timestamp']}", "",
             f"Experiment: **{experiment.get('name', 'n/a')}**. Selected: **{report['selected']['model_name']} / "
             f"{report['selected']['feature_set']}** ({selection.get('ranked_on', 'best mean CV balanced accuracy')}; "
             f"eligible feature sets: {', '.join(selection.get('eligible_feature_sets', []))}).", ""]
    lines += [f"- {note}" for note in selection.get("notes", [])]
    if plan.get("active"):
        lines.append(f"- Decision threshold for logreg / lightgbm set so at most {plan['target']:.0%} of correct "
                     f"{plan.get('source') or 'train_pool'} reps are flagged (out-of-fold).")
    else:
        lines.append(f"- Decision threshold {plan.get('value', 0.5)} for logreg / lightgbm"
                     + (f" ({plan['note']})." if plan.get("note") else "."))
    lines += ["", "Versions: " + ", ".join(f"{k}=`{v}`" for k, v in report["versions"].items()),
              f"Person reference: `{report.get('reference', {}).get('method', 'gold')}`. Train datasets: "
              f"{', '.join(report['train_datasets'])}; usable reps: {report['n_reps']['train_pool']} train_pool "
              f"({report['n_reps'].get('fitted', report['n_reps']['train_pool'])} fitted on), "
              f"{report['n_reps']['test']} test.", ""]
    if report.get("train_pool"):
        lines += ["| Source | Participants | Reps | Correct | Incorrect | Weight share |", "|---|---|---|---|---|---|"]
        for source, info in report["train_pool"].items():
            share = ("not trained on (CV-scored only)" if not info.get("trained_on", True)
                     else "unweighted" if info["weight_share"] is None else f"{info['weight_share']:.0%}")
            lines.append(f"| {source} | {info['participants']} | {info['reps']} | {info['correct']} | "
                         f"{info['incorrect']} | {share} |")
        lines.append("")
    if report.get("ai_generated_participants"):
        lines += [f"AI-generated participants (from the manifest): {', '.join(report['ai_generated_participants'])}"
                  + ("; excluded." if report.get("excluded_participants") else "; trained on."), ""]

    groups = sorted({g for c in report["combos"] for g in c.get("cv_by_source", {})})
    if groups:
        lines += ["## CV by source", "",
                  "Leave-one-participant-out CV; incorrect is the positive class. BA = balanced accuracy, mean ± std "
                  "over participants with both labels. Detection = share of incorrect reps flagged; FA = share of "
                  "correct reps flagged, both pooled over reps. `_excl_ai` drops AI-generated videos.", ""]
        header = ["Model", "Features"]
        for group in groups:
            header += [f"{group} BA", f"{group} detection", f"{group} FA"]
        lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        for combo in report["combos"]:
            cells = [combo["model_name"], combo["feature_set"]]
            for group in groups:
                entry = combo.get("cv_by_source", {}).get(group)
                if entry is None:
                    cells += ["n/a"] * 3
                    continue
                cells += [_format(entry["balanced_accuracy"]), _rate(entry["detection_rate"], entry["n_incorrect"]),
                          _rate(entry["false_alarm_rate"], entry["n_correct"])]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")

    lines += ["## Comparison", "",
              "Incorrect is the positive class. CV = leave-one-participant-out over train_pool, mean ± std across "
              "participants of every source. Test = participants never used for fitting, scored once.", ""]
    test_sets = sorted({dataset for combo in report["combos"] for dataset in combo["test"]})
    header = ["Model", "Features", "Threshold"] + [f"CV {m}" for m in METRICS]
    for dataset in test_sets:
        sample = next(c["test"][dataset] for c in report["combos"] if dataset in c["test"])
        if "false_alarm_check" in sample:
            header.append(f"Test {dataset} false-alarm rate")
        else:
            header += [f"Test {dataset} {m}" for m in METRICS]
    lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for combo in report["combos"]:
        cells = ([combo["model_name"], combo["feature_set"], f"{combo['threshold']:.3f}"]
                 + [_format(combo["cv"][m]) for m in METRICS])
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
    per_video = sorted({(d, pid) for d in test_sets for c in report["combos"]
                        for pid in c["test"].get(d, {}).get("by_participant", {})})
    if per_video:
        lines += ["## False alarms per single-class test participant", "",
                  "Share of correct reps flagged, per participant (a YouTube participant is one video).", ""]
        header = ["Model", "Features", "Threshold"] + [pid.split(":")[-1] for _, pid in per_video]
        lines += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        for combo in report["combos"]:
            cells = [combo["model_name"], combo["feature_set"], f"{combo['threshold']:.3f}"]
            for dataset, pid in per_video:
                check = combo["test"].get(dataset, {}).get("by_participant", {}).get(pid)
                cells.append("n/a" if check is None or check["false_alarm_rate"] is None
                             else f"{check['false_alarm_rate']:.2f} ({check['n_correct_reps']})")
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    lines += ["## Pooled CV confusion (selected combo)", ""]
    selected = next(c for c in report["combos"] if c["run_id"] == report["selected"]["run_id"])
    lines += [f"- {k}: {v}" for k, v in selected["cv"]["confusion"].items()] + [""]
    lines += ["## Why a rep is flagged", "", "Fitted on all train_pool participants.", ""]
    for combo in report["combos"]:
        lines.append(f"### {combo['model_name']} / {combo['feature_set']}")
        explanation = combo["explanation"]
        if "person_distance" in explanation:
            info = explanation["person_distance"]
            lines.append(f"Flagged when the largest robust z-distance from training correct reps exceeds "
                         f"{info['distance_limit']:.3g}:")
            lines += [f"- `{feature}`: center {center:.4g}, scale {info['robust_scale'][feature]:.4g}"
                      for feature, center in info["center"].items()]
        elif "rules" in explanation:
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
    parser.add_argument("--experiment", type=Path,
                        help="Experiment config JSON (default: the senior-pooled defaults, "
                             "a2/models/configs/senior_pooled_v1.json)")
    parser.add_argument("--gold-run", help="Gold run directory (default: <GOLD_OUTPUT_URI>/LATEST)")
    parser.add_argument("--train-datasets", nargs="+",
                        help="Datasets to train on (default: every dataset with train_pool participants)")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--target-false-alarm", type=float,
                        help="v1 option: set logreg / lightgbm thresholds so at most this share of correct "
                             "train_pool reps is flagged (out-of-fold); overrides the experiment's threshold policy")
    parser.add_argument("--no-save-model", action="store_true", help="Don't write the selected model to the registry")
    parser.add_argument("--predictions-dir", help="Default: <GOLD_OUTPUT_URI>/predictions")
    parser.add_argument("--reports-dir", default=str(REPORTS_DIR))
    parser.add_argument("--registry-dir", help="Default: a2/models/registry")
    parser.add_argument("--config", type=Path, default=LOCAL_CONFIG)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        from .registry import REGISTRY_DIR, save_model

        experiment = load_experiment(args.experiment)
        config = GoldConfig.load(args.config)
        run_dir = resolve_gold_run(args.gold_run, config)
        fitted = {}
        rows, report = run_training(load_gold(run_dir), experiment=experiment, seed=args.seed,
                                    train_datasets=args.train_datasets,
                                    target_false_alarm=args.target_false_alarm, fitted_out=fitted)
        predictions_dir = args.predictions_dir or Path(config.output_uri) / "predictions"
        paths = write_outputs(rows, report, predictions_dir, args.reports_dir)
        for name, path in paths.items():
            LOGGER.info("Saved %s: %s", name, path)
        LOGGER.info("Selected %s / %s", report["selected"]["model_name"], report["selected"]["feature_set"])
        if experiment.save_model and not args.no_save_model:
            model_dir = save_model(fitted[report["selected"]["run_id"]], report, paths,
                                   args.registry_dir or REGISTRY_DIR)
            LOGGER.info("Saved model (status candidate): %s", model_dir)
            LOGGER.info("Next: python -m a2.models.eval --predictions %s --register", paths["predictions"])
    except Exception as exc:
        LOGGER.error("Training failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
