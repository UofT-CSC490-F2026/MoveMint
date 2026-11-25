"""Synthetic faulty reps (from a2/models/augment.py): training-only rows and a flag check.

Synthetic rows never pass through load_gold, which keeps rejecting them for real-data
evaluation. Their person-relative features are rebuilt from the same person's real
calibration reps, so a synthetic rep is never part of anyone's reference.
"""

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from .data import FEATURES, KEYS, RAW_COLUMNS, apply_baselines, build_baselines, require_columns
from .findings import collect_findings
from a2.pipelines.shared.movement_features import FEATURES as MOVEMENT_FEATURES


SYNTHETIC_COLUMNS = ("synthetic_fault", "magnitude", "source_rep_id")
# The flag group (or unlocalized duration flag) an injected fault should produce.
EXPECTED_GROUP = {
    "too_shallow": "knee_range",
    "trunk_lean": "trunk_lean",
    "asymmetry": "knee_asymmetry",
    "too_fast": "rep_duration",
}


def load_synthetic(path: Path) -> pd.DataFrame:
    rows = pq.read_table(path).to_pandas()
    require_columns(rows, [*KEYS, *RAW_COLUMNS, *SYNTHETIC_COLUMNS, "participant_id", "source_dataset",
                           "exercise_id", "label_correct", "label_source", "is_usable"], str(path))
    if not rows.label_source.eq("synthetic").all() or rows.label_correct.astype(bool).any():
        raise ValueError(f"{path}: expected only incorrect rows with label_source='synthetic'")
    if rows.duplicated(KEYS).any():
        raise ValueError(f"{path}: synthetic rep keys must be unique")
    return rows


def with_real_baselines(synthetic: pd.DataFrame, calibration: pd.DataFrame) -> pd.DataFrame:
    """Rebuild relative features from real calibration; drop people without calibration."""
    known = set(calibration.participant_id)
    rows = synthetic[synthetic.participant_id.isin(known)].copy()
    rebuilt = apply_baselines(rows.to_dict("records"), build_baselines(calibration.to_dict("records")))
    rows = pd.DataFrame(rebuilt, columns=rows.columns)
    complete = np.isfinite(rows[list(FEATURES[:5])].to_numpy(dtype=float)).all(axis=1)
    return rows[complete].copy()


def training_rows(synthetic: pd.DataFrame, *, participants, sources) -> pd.DataFrame:
    """Synthetic reps allowed in a fit: only from the fold's own training people."""
    return synthetic[synthetic.participant_id.isin(set(participants))
                     & synthetic.source_dataset.isin(sources)]


def _plain(value):
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def model_input(row) -> dict:
    """The prediction contract's rep dict, with JSON-style nulls and Python booleans."""
    columns = [
        *KEYS, *RAW_COLUMNS, "participant_id", "exercise_id", "is_usable", "signal_leg",
        "knee_angle_min_deg", "knee_angle_max_deg", *MOVEMENT_FEATURES,
        "movement_feature_version", "movement_events_json",
    ]
    return {name: _plain(row[name]) for name in columns if name in row}


def top_flag(result: dict):
    """(top group name, all flagged names) from FormModel.predict; duration is 'rep_duration'."""
    scored = [(group["score"], group["group"]) for group in result.get("flagged_joint_groups", [])]
    scored += [(item["incorrectness_contribution"], "rep_duration")
               for item in result.get("unlocalized_flags", [])
               if item["feature"] == "rep_duration_ratio_to_baseline"]
    if not scored:
        return None, []
    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored[0][1], [name for _, name in scored]


def score_flags(model, synthetic: pd.DataFrame, calibration: pd.DataFrame) -> pd.DataFrame:
    """Run the real inference path on each synthetic rep and compare flags with the fault."""
    references = {person: [model_input(r) for _, r in group.sort_values(KEYS).iterrows()]
                  for person, group in calibration.groupby("participant_id")}
    out = []
    for _, row in synthetic.iterrows():
        calib = references.get(row.participant_id)
        if calib is None or len(calib) != 3:
            continue
        result = model.predict(model_input(row), calib)
        top, flagged = top_flag(result)
        findings = collect_findings(result)
        expected = EXPECTED_GROUP[row.synthetic_fault]
        out.append({
            "recording_id": row.recording_id, "rep_index": row.rep_index,
            "participant_id": row.participant_id, "source_dataset": row.source_dataset,
            "synthetic_fault": row.synthetic_fault, "magnitude": row.magnitude,
            "status": result["status"], "detected": result.get("predicted_correct") is False,
            "probability_correct": result.get("probability_correct"),
            "needs_review": result.get("needs_review", result.get("predicted_correct") is False),
            "movement_check_detected": bool(result.get("movement_findings")),
            "coaching_available": bool(findings),
            "coaching_sources": ",".join(sorted({source for item in findings for source in item["sources"]})),
            "coaching_features": ",".join(item["feature"] for item in findings),
            "top_flag": top, "flags": ",".join(flagged), "expected": expected,
            "top_matches": top == expected, "any_matches": expected in flagged,
        })
    return pd.DataFrame(out)


def flag_summary(scored: pd.DataFrame, by=("synthetic_fault",)) -> pd.DataFrame:
    """Detection rate, and how often the top / any flag names the injected fault."""
    assessed = scored[scored.status == "assessed"]
    detected = assessed[assessed.detected]
    groups = []
    for key, group in assessed.groupby(list(by)):
        hits = detected.loc[detected.index.intersection(group.index)]
        top = hits.top_flag.fillna("none").value_counts()
        groups.append({
            **dict(zip(by, key if isinstance(key, tuple) else (key,))),
            "n": len(group), "detected": float(group.detected.mean()),
            "review_rate": float(group.get("needs_review", group.detected).mean()),
            "movement_check_rate": float(group.movement_check_detected.mean()) if "movement_check_detected" in group else None,
            "coaching_available_rate": float(group.coaching_available.mean()) if "coaching_available" in group else None,
            "top_matches_if_detected": float(hits.top_matches.mean()) if len(hits) else None,
            "any_matches_if_detected": float(hits.any_matches.mean()) if len(hits) else None,
            "top_matches_overall": float(group.top_matches.mean()),
            "most_common_top_flags": ", ".join(f"{name} {count}" for name, count in top.head(3).items()),
        })
    return pd.DataFrame(groups)
