"""Broad runtime support checks against three approved personal reference reps."""

import numpy as np
import pandas as pd

from a2.pipelines.shared.features import apply_baselines, build_baselines

from .acceptance_gate import AcceptanceGate, DEFAULT_GATE_FEATURES, GateConfig
from .data import calibrated_rep, relative_movement
from .references import REFERENCE_REPS, reference_eligible


def assess_personal_baseline(model, rep: dict, references: list[dict]) -> dict:
    """Use personal reference measurements without changing the saved classifier.

    Three observations do not estimate a population novelty threshold. Limits
    instead expand reference ranges by three robust scales with prototype noise
    floors, and use a three-scale distance cutoff to the nearest reference rep.
    The caller must establish approval and route referrals through the heuristic.
    """
    if (not set(model.input_features) & set(DEFAULT_GATE_FEATURES)
            or len(references) != REFERENCE_REPS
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
    config = GateConfig(minimum_observations=REFERENCE_REPS, range_margin=3., neighbours=1)
    gate = AcceptanceGate.fit(frame, model.input_features, config)
    # Personal support comes from this person's three reps; distinct-participant
    # neighbours and learned cutoffs are reserved for offline population gates.
    gate.distance_active = np.isfinite(gate.scale)
    gate.distance_threshold = 3.
    result = gate.assess([scored.get(f) for f in gate.features])
    return {**result, "source": "personal_baseline", "reference_reps": REFERENCE_REPS,
            "features": list(gate.features),
            "tolerance_note": "Prototype three-scale personal reference checks; three reps do not estimate population novelty."}
