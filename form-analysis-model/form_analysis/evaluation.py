"""Classifier evaluation with explicit per-participant and per-source metrics."""

import numpy as np
import pandas as pd
from sklearn.metrics import balanced_accuracy_score, confusion_matrix, roc_auc_score

from .contracts import KEYS


def metrics(rows: pd.DataFrame) -> dict:
    """Incorrect is the positive class; single-class groups have no balanced accuracy."""
    y = ~rows.label_correct.to_numpy(dtype=bool)
    predicted = (~rows.predicted_correct.to_numpy(dtype=bool) if "predicted_correct" in rows
                 else rows.probability_correct.to_numpy() < 0.5)
    tn, fp, fn, tp = confusion_matrix(y, predicted, labels=[False, True]).ravel()
    both = len(set(y)) == 2
    per_person = [float(balanced_accuracy_score(~group.label_correct.astype(bool),
                  ~group.predicted_correct.astype(bool) if "predicted_correct" in group
                  else group.probability_correct < 0.5))
                  for _, group in rows.groupby("participant_id") if group.label_correct.nunique() == 2]
    assumed = rows.get("label_source", pd.Series("dataset", index=rows.index)).eq("assumed_normal")
    return {
        "n_reps": len(rows), "n_participants": int(rows.participant_id.nunique()),
        "label_basis": "cohort_assumption" if assumed.all() else "mixed" if assumed.any() else "form_labels",
        "n_assumed_normal_reps": int(assumed.sum()),
        "assumed_normal_flag_rate": float(predicted[assumed].mean()) if assumed.any() else None,
        "balanced_accuracy": float(balanced_accuracy_score(y, predicted)) if both else None,
        "participant_mean_balanced_accuracy": float(np.mean(per_person)) if per_person else None,
        "participant_std_balanced_accuracy": float(np.std(per_person)) if per_person else None,
        "false_alarm_rate": float(fp / (fp + tn)) if fp + tn else None,
        "incorrect_detection_rate": float(tp / (tp + fn)) if tp + fn else None,
        "incorrect_acceptance_rate": float(fn / (tp + fn)) if tp + fn else None,
        "gate_rejection_rate": float((~rows.gate_passed.astype(bool)).mean()) if "gate_passed" in rows else None,
        "roc_auc": float(roc_auc_score(y, 1 - rows.probability_correct)) if both else None,
        "confusion_matrix": [[int(tn), int(fp)], [int(fn), int(tp)]],
    }


def source_metrics(rows: pd.DataFrame) -> dict:
    return {str(source): metrics(group) for source, group in rows.groupby("source_dataset")}


def predictions(estimator, rows: pd.DataFrame, *, gate=None, threshold=0.5) -> pd.DataFrame:
    columns = KEYS + ["participant_id", "source_dataset", "label_correct"]
    columns += [name for name in ("label_source", "split_role") if name in rows]
    result = rows[columns].copy()
    result["probability_correct"] = estimator.predict_proba(rows[list(estimator.feature_names_in_)].astype(float))[:, 1]
    result["classifier_predicted_correct"] = result.probability_correct >= threshold
    result["predicted_correct"] = result.classifier_predicted_correct
    if gate is not None:
        if not set(gate.features) <= set(estimator.feature_names_in_):
            raise ValueError("acceptance gate features must be a subset of estimator inputs")
        assessments = [gate.assess(row) for row in rows[list(gate.features)].to_numpy(dtype=float)]
        result["gate_passed"] = [item["passed"] for item in assessments]
        result["gate_distance_score"] = [item["distance_score"] for item in assessments]
        result["gate_reasons"] = [";".join(item["reasons"]) for item in assessments]
        for key in ("out_of_range_features", "unsupported_features", "missing_features"):
            result[f"gate_{key}"] = [";".join(item[key]) for item in assessments]
        result["gate_status"] = [item["status"] for item in assessments]
        result["gate_range_failed"] = [item["range_failed"] for item in assessments]
        result["gate_distance_failed"] = [item["distance_failed"] for item in assessments]
        result["gate_feature_coverage"] = [item["feature_coverage"] for item in assessments]
        result["predicted_correct"] &= result.gate_passed
    return result


def gate_diagnostics(rows: pd.DataFrame) -> dict:
    """Separate referral mechanisms; these are not final heuristic form errors."""
    if "gate_passed" not in rows:
        return {}
    def counts(series):
        return series.fillna("").str.split(";").explode().loc[lambda s: s.ne("")].value_counts().to_dict()
    normal = rows.label_correct.astype(bool)
    accepted = rows.classifier_predicted_correct.astype(bool)
    rejected = ~rows.gate_passed.astype(bool)
    return {"reps": len(rows), "range_only_referrals": int((rows.gate_range_failed & ~rows.gate_distance_failed).sum()),
            "distance_only_referrals": int((~rows.gate_range_failed & rows.gate_distance_failed).sum()),
            "range_and_distance_referrals": int((rows.gate_range_failed & rows.gate_distance_failed).sum()),
            "unavailable": int(rows.gate_status.eq("unavailable").sum()),
            "additional_referrals": int((accepted & rejected).sum()),
            "additional_normal_referral_rate": float(rejected[accepted & normal].mean()) if (accepted & normal).any() else None,
            "reasons": counts(rows.gate_reasons),
            "normal_out_of_range_features": counts(rows.loc[normal, "gate_out_of_range_features"]),
            "unsupported_features": counts(rows.gate_unsupported_features),
            "missing_features": counts(rows.gate_missing_features)}
