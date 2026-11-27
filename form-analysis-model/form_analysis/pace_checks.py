"""Prototype pace coaching independent of the supervised form classifier."""

from statistics import median

from .comparisons import describe_comparison, finite


# A coaching tolerance relative to personal references, not a clinical speed limit.
MIN_DURATION_RATIO = 0.65


def check_pace(rep: dict, calibration: list[dict], *, minimum_duration_ratio: float = MIN_DURATION_RATIO) -> list[dict]:
    """Cue substantially shorter reps; slower later reps alone are never flagged."""
    if not finite(minimum_duration_ratio) or not 0 < minimum_duration_ratio < 1:
        raise ValueError("minimum_duration_ratio must be strictly between zero and one")
    durations = [float(row["rep_duration_ms"]) for row in calibration
                 if finite(row.get("rep_duration_ms")) and row["rep_duration_ms"] > 0]
    observed = rep.get("rep_duration_ms")
    if len(durations) != 3 or not finite(observed) or observed <= 0:
        return []
    reference = median(durations)
    if observed >= minimum_duration_ratio * reference:
        return []
    return [{
        "feature": "rep_duration_ratio_to_baseline", "issue": "shorter_rep_duration",
        "joint_ids": [], "source": "reference_relative_check",
        "minimum_duration_ratio": minimum_duration_ratio,
        "comparison": describe_comparison("rep_duration_ratio_to_baseline", rep,
                                          {"rep_duration_ref_ms": reference}),
    }]
