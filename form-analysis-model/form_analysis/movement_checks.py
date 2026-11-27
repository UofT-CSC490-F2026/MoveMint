"""Transparent reference-relative checks, separate from learned classification.

These prototype tolerances identify substantial measured shortfalls. They are
not clinical targets, chair-contact detection, or validated mistake labels.
"""

from statistics import median

from .comparisons import describe_comparison, finite
from .joint_flags import LEG_CHAINS


MIN_SHORTFALL_DEG = 15.0
MIN_SHORTFALL_FRACTION = 0.25


def check_movement(rep: dict, calibration: list[dict]) -> list[dict]:
    ranges = [float(r["knee_rom_deg"]) for r in calibration if finite(r.get("knee_rom_deg"))]
    if len(ranges) != 3 or min(ranges) < 1:
        return []
    reference_range = median(ranges)
    tolerance = max(MIN_SHORTFALL_DEG, MIN_SHORTFALL_FRACTION * reference_range)
    side = rep.get("signal_leg", "both")
    joints = list(LEG_CHAINS[side]) if side in LEG_CHAINS else [23, 24, 25, 26, 27, 28]
    findings = []
    for feature, sign, issue in (("knee_angle_min_deg", 1, "shallower_knee_bend"),
                                 ("knee_angle_max_deg", -1, "reduced_knee_extension")):
        values = [float(r[feature]) for r in calibration if finite(r.get(feature))]
        if len(values) != 3 or not finite(rep.get(feature)):
            continue
        expected = median(values)
        shortfall = sign * (float(rep[feature]) - expected)
        if shortfall >= tolerance:
            findings.append({"feature": feature, "issue": issue, "joint_ids": joints,
                             "source": "reference_relative_check", "tolerance_deg": tolerance,
                             "comparison": describe_comparison(feature, rep, {feature + "_ref": expected})})
    # Range alone cannot tell which endpoint was incomplete. Use it only when
    # the endpoint checks cannot already give a more useful explanation.
    if (not findings and finite(rep.get("knee_rom_deg"))
            and reference_range - float(rep["knee_rom_deg"]) >= tolerance):
        findings.append({"feature": "knee_rom_ratio_to_baseline", "issue": "reduced_knee_range",
                         "joint_ids": joints, "source": "reference_relative_check",
                         "tolerance_deg": tolerance,
                         "comparison": describe_comparison("knee_rom_ratio_to_baseline", rep,
                                                           {"knee_rom_ref_deg": reference_range})})
    return findings
