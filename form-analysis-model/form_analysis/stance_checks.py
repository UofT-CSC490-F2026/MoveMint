"""Experimental stance-width observations for review, independent of the verdict."""

import math
from statistics import median

from .contracts import rep_key
from .references import REFERENCE_REPS, reference_order

MEASUREMENT = "stance_width_norm"

# Initial engineering tolerances in hip widths, pending review on recordings.
MIN_DIFFERENCE = 0.20
RELATIVE_DIFFERENCE = 0.25


def stance_observation(rep, references, sources, *, approved):
    if rep.get("exercise_id") != "sit_to_stand":
        return None
    if not approved:
        return {"status": "unavailable", "reason": "no_approved_reference"}
    if rep.get("camera_view") != "front":
        return {"status": "unavailable", "reason": "front_view_required"}
    if len(references) != REFERENCE_REPS:
        return {"status": "unavailable", "reason": "missing_reference"}
    if rep_key(rep) in {rep_key(reference) for reference in references}:
        return {"status": "reference"}
    if reference_order(rep, sources) <= reference_order(references[-1], sources):
        return {"status": "unavailable", "reason": "before_reference"}
    observed = rep.get(MEASUREMENT)
    if not rep["is_usable"] or rep.get("calibration_status") != "ok" or observed is None or not math.isfinite(observed):
        return {"status": "unavailable", "reason": "unreliable_tracking"}
    widths = [reference.get(MEASUREMENT) for reference in references]
    if any(value is None or not math.isfinite(value) for value in widths):
        return {"status": "unavailable", "reason": "missing_reference_measurement"}
    reference = median(widths)
    tolerance = max(MIN_DIFFERENCE, reference * RELATIVE_DIFFERENCE)
    if max(widths) - min(widths) > tolerance:
        return {"status": "unavailable", "reason": "inconsistent_reference"}
    difference = observed - reference
    direction = "within_reference"
    if abs(difference) > tolerance:
        direction = "wider" if difference > 0 else "narrower"
    return {"status": "measured", "direction": direction, "observed": observed,
            "reference": reference, "tolerance": tolerance, "unit": "hip_widths"}
