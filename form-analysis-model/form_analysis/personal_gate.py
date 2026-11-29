"""Broad runtime support checks against three approved personal reference reps."""

import numpy as np
import pandas as pd

from data_pipeline.shared.features import apply_baselines, build_baselines

from .acceptance_gate import AcceptanceGate, GateConfig
from .data import calibrated_rep, relative_movement
from .references import REFERENCE_REPS, reference_eligible


def assess_personal_baseline(model, rep: dict, references: list[dict]) -> dict:
    """Use personal reference measurements without changing the saved classifier.

    Three observations do not estimate a population novelty threshold. Limits
    instead expand reference ranges by three robust scales with prototype noise
    floors, and use a three-scale distance cutoff to the nearest reference rep.
    The caller must establish approval and route referrals through the heuristic.
    """
    if (not model.input_features or len(references) != REFERENCE_REPS
            or any(not reference_eligible(row) for row in references)
            or any(row.get("participant_id") != rep.get("participant_id")
                   or row.get("camera_view") != rep.get("camera_view") for row in references)):
        return {"enabled": False, "source": "personal_baseline", "passed": None,
                "reasons": ["approved_baseline_unavailable"]}
    # calibrated_rep checks distinct identities, usable measurements and that the
    # assessed rep is not one of the references. References never grow over time.
    scored = calibrated_rep(rep, references)
    baseline_rows = apply_baselines([dict(row) for row in references], build_baselines(references))
    if model.movement_reference == "person_relative":
        scored = relative_movement(scored, references)
        baseline_rows = [relative_movement(row, references) for row in baseline_rows]
    frame = pd.DataFrame(baseline_rows)
    # These labels express user approval of the baseline, not model predictions.
    frame["label_correct"], frame["label_source"] = True, "approved_personal_baseline"
    for feature in model.input_features:
        if feature not in frame:
            frame[feature] = np.nan
    config = GateConfig(features=tuple(model.input_features), minimum_observations=2,
                        range_margin=3., neighbours=1)
    gate = AcceptanceGate.fit(frame, model.input_features, config)
    # Personal support comes from this person's three reps; distinct-participant
    # neighbours and learned cutoffs are reserved for offline population gates.
    gate.distance_active = np.isfinite(gate.scale)
    gate.distance_threshold = 3.
    values = np.array([scored.get(f) for f in gate.features], dtype=float)
    result = gate.assess(values)
    checked = np.isfinite(values) & np.isfinite(gate.scale)
    # Check every comparable measurement even when many other joints are hidden.
    # Missing data is disclosed, rather than converted into a form-error veto.
    # Distance is skipped when joint coverage is insufficient; independent range
    # checks still catch an extreme in any available feature without dilution.
    reasons = [r for r in result["reasons"] if r not in
               ("insufficient_feature_coverage", "insufficient_reference_support")]
    if result["distance_score"] is None:
        reasons = [r for r in reasons if r != "outside_known_good_region"]
        result["distance_failed"] = False
    result.update(passed=not reasons, reasons=reasons,
                  status="outside" if reasons else "supported" if checked.all() else "partial")
    if not checked.any():
        result.update(enabled=False, passed=None, status="unavailable", reasons=["no_comparable_measurements"])
    return {**result, "source": "personal_baseline", "reference_reps": REFERENCE_REPS,
            "features": list(gate.features),
            "checked_features": [f for f, valid in zip(gate.features, checked) if valid],
            "unchecked_features": [f for f, valid in zip(gate.features, checked) if not valid],
            "baseline_observation_counts": {f: int(np.isfinite(frame[f].to_numpy(dtype=float)).sum()) for f in gate.features},
            "noise_floors": {f: dict(config.noise_floors).get(f) for f in gate.features},
            "feature_ranges": gate.summary()["feature_ranges"],
            "distance_status": "assessed" if result["distance_score"] is not None else "skipped_insufficient_coverage",
            "tolerance_note": "Prototype three-scale personal reference checks; three reps do not estimate population novelty."}
