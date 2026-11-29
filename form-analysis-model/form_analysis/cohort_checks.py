"""Cohort-assumed-normal checks through the same inference and findings as the app.

These flag rates are proxies for unwanted coaching, not measured form accuracy.
No LLM requests are made. Calibration reps are supplied separately and not scored.
"""

import pandas as pd

from .data import KEYS, model_input
from .findings import collect_findings


def cohort_predictions(model, rows: pd.DataFrame, calibration: pd.DataFrame) -> pd.DataFrame:
    references = {person: [model_input(row) for _, row in group.iterrows()]
                  for person, group in calibration.groupby("participant_id")}
    results = []
    for _, row in rows[rows.label_source.eq("assumed_normal")].iterrows():
        refs = references.get(row.participant_id, [])
        if len(refs) != 3:
            continue
        prediction = model.predict(model_input(row), refs)
        findings = collect_findings(prediction)
        results.append({
            **{key: row[key] for key in (*KEYS, "participant_id", "source_dataset", "split_role")},
            "status": prediction["status"],
            "classifier_flagged": prediction.get("predicted_correct") is False,
            "raw_classifier_flagged": prediction.get("classifier_predicted_correct", prediction.get("predicted_correct")) is False,
            "gate_rejected": prediction.get("acceptance_gate", {}).get("passed") is False,
            "form_flagged": prediction.get("form_needs_review", False),
            "pace_flagged": bool(prediction.get("pace_findings")),
            "review_flagged": prediction.get("needs_review", False),
            "coaching_available": bool(findings),
            "coaching_features": ",".join(finding["feature"] for finding in findings),
        })
    return pd.DataFrame(results)


def summarize_cohorts(predictions: pd.DataFrame) -> list[dict]:
    if predictions.empty:
        return []
    results = []
    for (source, role), group in predictions.groupby(["source_dataset", "split_role"]):
        assessed = group[group.status == "assessed"]
        results.append({
            "source_dataset": source, "split_role": role, "label_basis": "cohort_assumption",
            "n_reps": len(group), "n_assessed": len(assessed),
            "n_participants": int(group.participant_id.nunique()),
            **{name + "_count": int(assessed[name].sum()) for name in (
                "classifier_flagged", "raw_classifier_flagged", "gate_rejected", "form_flagged", "pace_flagged", "review_flagged", "coaching_available",
            )},
            **{name + "_rate": float(assessed[name].mean()) if len(assessed) else None for name in (
                "classifier_flagged", "raw_classifier_flagged", "gate_rejected", "form_flagged", "pace_flagged", "review_flagged", "coaching_available",
            )},
        })
    return results
