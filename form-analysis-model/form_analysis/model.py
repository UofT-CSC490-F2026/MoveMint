"""Small tabular classifiers and conservative, measurement-based prediction output."""

from dataclasses import dataclass
import json

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .data import FEATURES, calibrated_rep
from .comparisons import add_comparisons
from .joint_flags import DEFAULT_JOINT_FLAG_THRESHOLD, flag_joints, validate_joint_flag_threshold
from .movement_checks import check_movement


MODEL_NAMES = ("logistic", "boosted_trees")


def make_estimator(name: str, seed: int) -> Pipeline:
    """All learned preprocessing lives inside each fold's estimator."""
    if name == "logistic":
        classifier = LogisticRegression(C=1.0, max_iter=2000, random_state=seed)
    elif name == "boosted_trees":
        classifier = HistGradientBoostingClassifier(
            max_iter=100, max_leaf_nodes=7, min_samples_leaf=10,
            l2_regularization=1.0, early_stopping=False, random_state=seed,
        )
    else:
        raise ValueError(f"unknown model: {name}")
    return Pipeline([
        ("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scale", StandardScaler()), ("classifier", classifier),
    ])


def fit_estimator(name: str, rows: pd.DataFrame, seed: int, *, features=FEATURES) -> Pipeline:
    if set(rows.label_correct.astype(int)) != {0, 1}:
        raise ValueError("each training fold must contain both correct and incorrect reps")
    # Equal participant mass first, then equal class mass; compute on training rows only.
    weights = 1.0 / rows.groupby("participant_id").participant_id.transform("size")
    for label in (False, True):
        mask = rows.label_correct == label
        weights.loc[mask] /= weights.loc[mask].sum()
    weights *= len(rows) / weights.sum()
    estimator = make_estimator(name, seed)
    estimator.fit(rows[list(features)].astype(float), rows.label_correct.astype(int),
                  classifier__sample_weight=weights.to_numpy())
    return estimator


@dataclass
class FormModel:
    """Saved estimator with a versioned input contract; no label inputs at inference."""

    name: str
    estimator: Pipeline
    feature_set_version: str = "fs_v1"
    threshold: float = 0.5
    input_features: tuple = FEATURES
    model_input_version: str = "six_features_v1"
    untrained_features: tuple = ()

    def predict(self, rep: dict, calibration: list[dict], *,
                joint_flag_threshold: float = DEFAULT_JOINT_FLAG_THRESHOLD) -> dict:
        joint_flag_threshold = validate_joint_flag_threshold(joint_flag_threshold)
        empty_flags = flag_joints([], predicted_correct=True, threshold=joint_flag_threshold)
        row = calibrated_rep(rep, calibration)
        features = self.input_features
        values = np.array([[row.get(name) for name in features]], dtype=float)
        # Missing asymmetry is expected with a hidden leg, but key movement signals are required.
        if (not np.isfinite(values[0, [0, 1, 2, 3, 4]]).all()
                or (self.model_input_version == "movement_v2" and
                    (row.get("movement_feature_version") != "movement_v2" or
                     any(name not in row for name in features[len(FEATURES):]) or
                     not np.isfinite(values[0, len(FEATURES):]).any()))):
            return {"status": "insufficient_data", "predicted_correct": None,
                    "probability_correct": None, "corrections": [],
                    **empty_flags, "joint_flagging_status": "insufficient_data",
                    "message": "There is not enough reliable movement data to assess this rep."}
        frame = pd.DataFrame(values, columns=features)
        probability = float(self.estimator.predict_proba(frame)[0, 1])
        correct = probability >= self.threshold
        evidence = []
        if self.name == "logistic":
            transformed = self.estimator[:-1].transform(frame)[0]
            contributions = transformed * self.estimator.named_steps["classifier"].coef_[0]
            for index in np.argsort(np.abs(contributions))[::-1]:
                if not np.isfinite(values[0, index]):
                    continue
                evidence.append({
                    "feature": features[index], "value": float(values[0, index]),
                    "contribution_to_correct_log_odds": float(contributions[index]),
                })
        elif self.model_input_version == "movement_v2":
            # Conditional sensitivity, NOT an additive decomposition or SHAP:
            # replace one standardized input by zero (training mean after
            # imputation) while holding all other inputs fixed.
            transformed = self.estimator[:-1].transform(frame)[0]
            replacements = np.tile(transformed, (len(features), 1))
            np.fill_diagonal(replacements, 0.0)
            alternate = self.estimator.named_steps["classifier"].predict_proba(replacements)[:,1]
            def logit(p):
                p = np.clip(p, 1e-9, 1-1e-9)
                return np.log(p/(1-p))
            effects = logit(probability)-logit(alternate)
            for index in np.argsort(np.abs(effects))[::-1]:
                if np.isfinite(values[0,index]):
                    evidence.append({"feature":features[index],"value":float(values[0,index]),
                                     "contribution_to_correct_log_odds":float(effects[index])})
        evidence = add_comparisons(evidence, row, calibration)
        flags = flag_joints(evidence, predicted_correct=bool(correct), threshold=joint_flag_threshold,
                            signal_leg=rep.get("signal_leg", "both"))
        movement_findings = check_movement(rep, calibration)
        events = json.loads(rep.get("movement_events_json") or "[]")
        for group in flags["flagged_joint_groups"]:
            names = {item["feature"] for item in group["supporting_features"]}
            group["measurement_events"] = [event for event in events if event["feature"] in names]
        return {
            "status": "assessed", "predicted_correct": bool(correct),
            "exercise_id": rep["exercise_id"],
            "exercise": rep.get("exercise", {
                "id": rep["exercise_id"],
                "name": rep.get("exercise_name", rep["exercise_id"].replace("_", " ").capitalize()),
            }),
            "probability_correct": probability, "threshold": self.threshold,
            "needs_review": not bool(correct) or bool(movement_findings),
            "movement_findings": movement_findings,
            "movement_check_note": "Prototype checks compare knee depth, extension and range with three reference reps; they do not confirm chair contact or a clinical error.",
            "message": ("This rep resembles the correctly performed reps in the training data."
                        if correct else "This rep differs from the correctly performed reps in the training data. "
                        "The model cannot yet identify a specific correction."),
            "evidence": evidence, "corrections": [],
            "model_input_version": self.model_input_version,
            "input_features": list(features),
            "missing_features": [name for i, name in enumerate(features) if not np.isfinite(values[0,i])],
            "untrained_features": list(self.untrained_features),
            "movement_measurements": {name: row.get(name) for name in features[len(FEATURES):]},
            "movement_events": events,
            "attribution_method": ("additive_logistic" if self.name == "logistic" else
                                   "single_feature_replacement" if self.model_input_version == "movement_v2" else "unsupported_model"),
            **flags,
            "joint_flagging_status": "available" if self.name == "logistic" or self.model_input_version == "movement_v2" else "unsupported_model",
            "joint_flagging_note": "Flagged joints belong to the measurement chains supporting an incorrect prediction; individual causal joints and mistake types are unresolved.",
            "evidence_note": ("Feature contributions describe the model decision, not a diagnosis or a validated mistake type."
                              if self.name == "logistic" else "Feature replacement effects describe sensitivity to replacing one input with its training mean. They are not additive, causal, calibrated confidence, or validated mistake types."),
        }
