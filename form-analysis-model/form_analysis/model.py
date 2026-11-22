"""Small tabular classifiers and conservative, measurement-based prediction output."""

from dataclasses import dataclass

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


def validate_synthetic_weight(value):
    if value is None:
        return None
    value = float(value)
    if not 0 < value < 1:
        raise ValueError("synthetic_weight must be strictly between 0 and 1")
    return value


def fit_estimator(name: str, rows: pd.DataFrame, seed: int, *,
                  synthetic_weight: float | None = None) -> Pipeline:
    """Fit with balanced weights.

    synthetic_weight, when set, fixes the share of the incorrect class's weight held by
    synthetic reps (label_source == "synthetic"); real mistakes keep the rest, however
    many synthetic reps there are. None keeps the original weighting.
    """
    synthetic_weight = validate_synthetic_weight(synthetic_weight)
    if set(rows.label_correct.astype(int)) != {0, 1}:
        raise ValueError("each training fold must contain both correct and incorrect reps")
    # Equal participant mass first, then equal class mass; compute on training rows only.
    weights = 1.0 / rows.groupby("participant_id").participant_id.transform("size")
    for label in (False, True):
        mask = rows.label_correct == label
        weights.loc[mask] /= weights.loc[mask].sum()
    if synthetic_weight is not None and "label_source" in rows:
        synthetic = rows.label_source.eq("synthetic").to_numpy()
        real_incorrect = (~rows.label_correct.astype(bool)).to_numpy() & ~synthetic
        if synthetic.any():
            if not real_incorrect.any():
                raise ValueError("synthetic_weight needs real incorrect reps in the training fold")
            weights.loc[synthetic] *= synthetic_weight / weights.loc[synthetic].sum()
            weights.loc[real_incorrect] *= (1 - synthetic_weight) / weights.loc[real_incorrect].sum()
    weights *= len(rows) / weights.sum()
    estimator = make_estimator(name, seed)
    estimator.fit(rows[list(FEATURES)].astype(float), rows.label_correct.astype(int),
                  classifier__sample_weight=weights.to_numpy())
    return estimator


@dataclass
class FormModel:
    """Saved estimator with a versioned input contract; no label inputs at inference."""

    name: str
    estimator: Pipeline
    feature_set_version: str = "fs_v1"
    threshold: float = 0.5

    def predict(self, rep: dict, calibration: list[dict], *,
                joint_flag_threshold: float = DEFAULT_JOINT_FLAG_THRESHOLD) -> dict:
        joint_flag_threshold = validate_joint_flag_threshold(joint_flag_threshold)
        empty_flags = flag_joints([], predicted_correct=True, threshold=joint_flag_threshold)
        row = calibrated_rep(rep, calibration)
        values = np.array([[row.get(name) for name in FEATURES]], dtype=float)
        # Missing asymmetry is expected with a hidden leg, but key movement signals are required.
        if not np.isfinite(values[0, [0, 1, 2, 3, 4]]).all():
            return {"status": "insufficient_data", "predicted_correct": None,
                    "probability_correct": None, "corrections": [],
                    **empty_flags, "joint_flagging_status": "insufficient_data",
                    "message": "There is not enough reliable movement data to assess this rep."}
        frame = pd.DataFrame(values, columns=FEATURES)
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
                    "feature": FEATURES[index], "value": float(values[0, index]),
                    "contribution_to_correct_log_odds": float(contributions[index]),
                })
        evidence = add_comparisons(evidence, row, calibration)
        flags = flag_joints(evidence, predicted_correct=bool(correct), threshold=joint_flag_threshold,
                            signal_leg=rep.get("signal_leg", "both"))
        return {
            "status": "assessed", "predicted_correct": bool(correct),
            "probability_correct": probability, "threshold": self.threshold,
            "message": ("This rep resembles the correctly performed reps in the training data."
                        if correct else "This rep differs from the correctly performed reps in the training data. "
                        "The model cannot yet identify a specific correction."),
            "evidence": evidence, "corrections": [],
            **flags,
            "joint_flagging_status": "available" if self.name == "logistic" else "unsupported_model",
            "joint_flagging_note": "Flagged joints belong to the measurement chains supporting an incorrect prediction; individual causal joints and mistake types are unresolved.",
            "evidence_note": "Feature contributions describe the model decision, not a diagnosis or a validated mistake type.",
        }
