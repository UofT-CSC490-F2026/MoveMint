"""Arm-position checks against the person's own reference reps, separate from the classifier.

Standard chair-stand tests (CDC STEADI 30-second chair stand, 5x sit-to-stand)
ask for arms crossed and score a stand that needs the arms as unable. Research
describes pushing up with the hands as a common compensation for strength or
balance, not an injury risk, so the cue is gentle. There is no arm setting:
the person's first three reference reps show how they do the exercise, so
someone whose references use their hands is never cued for using them.
"""

from data_pipeline.shared.arm_position import EXERCISES

SUPPORT_CUE = "Try with your arms crossed if you feel steady; use your hands if you need them for balance."


def arm_rule_applies(rep: dict) -> bool:
    """The arm rule is designed for sit-to-stand only."""
    return rep.get("exercise_id") in EXERCISES


def _uses_support(position: str | None) -> bool | None:
    return None if position is None else position == "hands_support"


def _reference_support(calibration: list[dict]) -> set:
    return {_uses_support(row.get("arm_position")) for row in calibration}


def reference_arm_status(calibration: list[dict]) -> str:
    """Whether the reference reps agree on using the hands for support.

    ok: they all used the hands, or none did; unclear: a position was not
    measurable; mixed: some did and some did not. Crossed vs free arms never
    counts as mixed: only the use of the hands for support changes the movement.
    """
    support = _reference_support(calibration)
    if not calibration or None in support:
        return "unclear"
    return "mixed" if len(support) > 1 else "ok"


def check_arm_position(rep: dict, calibration: list[dict]) -> list[dict]:
    """Cue hands used for support when none of the person's reference reps used them."""
    if rep.get("arm_position") != "hands_support" or reference_arm_status(calibration) != "ok":
        return []
    if _reference_support(calibration) != {False}:
        return []
    return [{
        "feature": "arm_position", "issue": "hands_used_for_support",
        "support_type": rep.get("arm_support_type"),
        "joint_ids": [13, 14, 15, 16], "source": "arm_position_check", "cue": SUPPORT_CUE,
    }]


def arm_position_changed(rep: dict, calibration: list[dict]) -> bool:
    """True when this rep used the hands differently from its references, so form comparison is unfair."""
    support = _uses_support(rep.get("arm_position"))
    references = _reference_support(calibration)
    return support is not None and None not in references and references != {support}
