"""Per-participant metrics, summarised as mean and std across participants.

Incorrect reps are the positive class for F1 and ROC-AUC (a flagged rep).
"""

import numpy as np
from sklearn.metrics import balanced_accuracy_score, confusion_matrix, f1_score, roc_auc_score


METRICS = ("balanced_accuracy", "roc_auc", "f1_incorrect")


def participant_metrics(y_correct, proba_correct, predicted_correct):
    y_incorrect = 1 - np.asarray(y_correct, dtype=int)
    flagged = 1 - np.asarray(predicted_correct, dtype=int)
    metrics = {
        "n_reps": int(len(y_incorrect)),
        "balanced_accuracy": float(balanced_accuracy_score(y_incorrect, flagged))
        if len(np.unique(y_incorrect)) > 1 else None,
        "f1_incorrect": float(f1_score(y_incorrect, flagged, zero_division=0)),
        "roc_auc": None,
    }
    if len(np.unique(y_incorrect)) > 1:
        metrics["roc_auc"] = float(roc_auc_score(y_incorrect, 1 - np.asarray(proba_correct, dtype=float)))
    return metrics


def summarise(predictions):
    """predictions: DataFrame with participant_id, y, predicted_proba_correct, predicted_correct."""
    per_participant = {}
    for participant_id, group in predictions.groupby("participant_id", sort=True):
        per_participant[participant_id] = participant_metrics(
            group["y"], group["predicted_proba_correct"], group["predicted_correct"])
    summary = {}
    for name in METRICS:
        values = [m[name] for m in per_participant.values() if m[name] is not None]
        summary[name] = {"mean": float(np.mean(values)) if values else None,
                         "std": float(np.std(values)) if values else None,
                         "n_participants": len(values)}
    y_incorrect = 1 - predictions["y"].astype(int)
    flagged = 1 - predictions["predicted_correct"].astype(int)
    tn, fp, fn, tp = confusion_matrix(y_incorrect, flagged, labels=[0, 1]).ravel()
    summary["confusion"] = {"true_incorrect_flagged": int(tp), "true_incorrect_missed": int(fn),
                            "true_correct_flagged": int(fp), "true_correct_passed": int(tn)}
    return summary, per_participant


def false_alarm_check(predictions):
    """For single-class (all correct) datasets: specificity and false-alarm rate on correct reps."""
    correct = predictions[predictions["y"] == 1]
    if correct.empty:
        return {"n_correct_reps": 0, "specificity": None, "false_alarm_rate": None}
    specificity = float(correct["predicted_correct"].astype(bool).mean())
    return {"n_correct_reps": int(len(correct)), "specificity": specificity,
            "false_alarm_rate": 1 - specificity}


def pooled_rates(predictions):
    """Rep-level rates pooled over participants: share of incorrect reps flagged (detection) and
    share of correct reps flagged (false alarms). Used where participants are too few or too
    unbalanced for a per-participant mean (the senior videos)."""
    flagged = ~predictions["predicted_correct"].astype(bool)
    incorrect, correct = predictions["y"] == 0, predictions["y"] == 1
    return {"n_reps": int(len(predictions)), "n_participants": int(predictions["participant_id"].nunique()),
            "n_incorrect": int(incorrect.sum()), "n_correct": int(correct.sum()),
            "detection_rate": float(flagged[incorrect].mean()) if incorrect.any() else None,
            "false_alarm_rate": float(flagged[correct].mean()) if correct.any() else None}
