"""Classifier evaluation with explicit per-participant and per-source metrics."""

import numpy as np
import pandas as pd
from sklearn.metrics import balanced_accuracy_score, confusion_matrix, roc_auc_score

from .contracts import KEYS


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
