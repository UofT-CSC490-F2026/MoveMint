"""Describe measured differences from calibration without prescribing corrections."""

import math
from statistics import median

from .data import build_baselines, reference_shifts
from data_pipeline.shared.movement_features import SPECS


# feature -> (raw measurement, baseline field, readable measurement, unit, reference kind)
COMPARISONS = {
    "knee_angle_min_deg": (
        "knee_angle_min_deg", "knee_angle_min_deg_ref", "Knee angle at the deepest bend", "deg", "calibration_median"),
    "knee_angle_max_deg": (
        "knee_angle_max_deg", "knee_angle_max_deg_ref", "Greatest knee extension", "deg", "calibration_median"),
    "knee_rom_ratio_to_baseline": (
        "knee_rom_deg", "knee_rom_ref_deg", "Knee range of motion", "deg", "calibration_median"),
    "knee_rom_pct_of_person_max": (
        "knee_rom_deg", "knee_rom_max_ref_deg", "Knee range of motion", "deg", "calibration_maximum"),
    "rep_duration_ratio_to_baseline": (
        "rep_duration_ms", "rep_duration_ref_ms", "Rep duration", "ms", "calibration_median"),
    "trunk_lean_delta_deg": (
        "trunk_lean_max_deg", "trunk_lean_ref_deg", "Maximum trunk lean", "deg", "calibration_median"),
    "knee_asymmetry_delta_deg": (
        "knee_asymmetry_max_deg", "knee_asymmetry_ref_deg",
        "Maximum difference between left and right knee angles", "deg", "calibration_median"),
    "knee_peak_velocity_norm": (
        "knee_peak_velocity_norm", "normalized_speed_ref", "Normalized knee movement speed",
        "dimensionless", "calibration_median"),
}
COMPARISONS.update({name: (name, name + "_ref", label, unit, "calibration_median")
                    for name, (label, unit, _) in SPECS.items()})
COMPARISONS.update({
    # Direction (wider or narrower) comes from the stance width itself.
    "stance_width_shift": ("stance_width_norm", "stance_width_norm_ref", "Stance width", "hip widths", "calibration_median"),
    "arm_position_shift": ("arm_position_shift", "arm_position_shift_ref",
                           "Wrist distance from the reference reps' position, beyond normal variation",
                           "torso lengths", "calibration_median"),
})


def finite(value) -> bool:
    return value is not None and math.isfinite(float(value))


def describe_comparison(feature: str, rep: dict, reference: dict) -> dict:
    """Return physical units and signed direction separately from model attribution."""
    raw, baseline, label, unit, kind = COMPARISONS[feature]
    observed, expected = rep.get(raw), reference.get(baseline)
    result = {
        "direction": "unavailable", "observed_value": float(observed) if finite(observed) else None,
        "reference_value": float(expected) if finite(expected) else None,
        "reference_kind": kind, "unit": unit, "signed_difference": None,
        "absolute_difference": None, "percent_difference": None,
        "description": f"{label} could not be compared because a measurement or reference is unavailable.",
    }
    if not finite(observed) or not finite(expected):
        return result
    observed, expected = float(observed), float(expected)
    difference = observed - expected
    equal = math.isclose(observed, expected, rel_tol=1e-9, abs_tol=1e-9)
    direction = "at_reference" if equal else "above_reference" if difference > 0 else "below_reference"
    percent = None if expected == 0 else 100 * difference / abs(expected)
    reference_label = "maximum in your reference reps" if kind == "calibration_maximum" else "median of your reference reps"
    if equal:
        description = f"{label} matched the {reference_label}."
    else:
        relation = "greater" if difference > 0 else "smaller"
        if feature == "rep_duration_ratio_to_baseline":
            relation = "longer" if difference > 0 else "shorter"
        elif feature == "stance_width_shift":
            relation = "wider" if difference > 0 else "narrower"
        magnitude = f"{abs(difference):.3g} {unit}" if percent is None else f"{abs(percent):.3g}%"
        description = f"{label} was {magnitude} {relation} than the {reference_label}."
        if feature == "arm_position_shift":
            description = (f"Your wrists were {abs(difference):.2g} torso lengths further from where your "
                           "reference reps held them than normal rep-to-rep variation.")
    result.update(direction=direction, signed_difference=difference,
                  absolute_difference=abs(difference), percent_difference=percent,
                  description=description)
    return result


def add_comparisons(evidence: list[dict], rep: dict, calibration: list[dict]) -> list[dict]:
    """Use canonical baseline values; speed comparison is descriptive only."""
    reference = dict(build_baselines(calibration)[0])
    speeds = [float(row["knee_peak_velocity_norm"]) for row in calibration
              if finite(row.get("knee_peak_velocity_norm"))]
    reference["normalized_speed_ref"] = median(speeds) if speeds else None
    for name in SPECS:
        measured = [float(row[name]) for row in calibration if finite(row.get(name))]
        reference[name + "_ref"] = median(measured) if measured else None
    reference["arm_position_shift_ref"] = 0.0
    rep = {**rep, **reference_shifts(rep, calibration)}
    return [{**item, "comparison": describe_comparison(item["feature"], rep, reference)}
            for item in evidence]
