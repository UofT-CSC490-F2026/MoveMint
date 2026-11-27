"""Estimator construction and fold-local participant/class weighting."""

import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .contracts import FEATURES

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


def validate_synthetic_weight(value: float | None) -> float | None:
    if value is None:
        return None
    value = float(value)
    if not 0 < value < 1:
        raise ValueError("synthetic_weight must be strictly between 0 and 1")
    return value


def fit_estimator(
    name: str,
    rows: pd.DataFrame,
    seed: int,
    *,
    features=FEATURES,
    synthetic_weight: float | None = None,
) -> Pipeline:
    """Fit with balanced participant/class weights and an optional synthetic share.

    The share controls synthetic reps' total weight within the incorrect class,
    independently of how many synthetic examples are supplied.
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
    estimator.fit(rows[list(features)].astype(float), rows.label_correct.astype(int),
                  classifier__sample_weight=weights.to_numpy())
    return estimator
