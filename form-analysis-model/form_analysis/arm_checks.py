"""Arm-position checks against the person's chosen arm position, separate from the classifier.

Standard chair-stand tests (CDC STEADI 30-second chair stand, 5x sit-to-stand)
ask for arms crossed and score a stand that needs the arms as unable. Research
describes pushing up with the hands as a common compensation for strength or
balance, not an injury risk, so the cue is gentle and people who need their
hands can choose that setting and never receive it.
"""

from a2.pipelines.shared.arm_position import EXERCISES, POSITIONS

SUPPORT_CUE = "Try with your arms crossed if you feel steady; use your hands if you need them for balance."


def validate_arm_setting(setting: str) -> str:
    if setting not in POSITIONS:
        raise ValueError(f"arm_position must be one of {', '.join(POSITIONS)}")
    return setting


def arm_rule_applies(rep: dict) -> bool:
    """The arm rule is designed for sit-to-stand only."""
    return rep.get("exercise_id") in EXERCISES


def _uses_support(position: str | None) -> bool | None:
    return None if position is None else position == "hands_support"


def reference_arm_status(calibration: list[dict], setting: str) -> str:
    """Whether the reference reps used the hands the way the person's setting says.

    ok: all references agree with the setting; unclear: a position was not
    measurable; mixed: references disagree with each other; different_from_setting:
    they agree with each other but not with the setting. Crossed vs free arms
    never blocks: only the use of the hands for support changes the movement.
    """
    validate_arm_setting(setting)
    support = [_uses_support(row.get("arm_position")) for row in calibration]
    if any(value is None for value in support):
        return "unclear"
    if len(set(support)) > 1:
        return "mixed"
    return "ok" if support[0] == (setting == "hands_support") else "different_from_setting"


def check_arm_position(rep: dict, setting: str) -> list[dict]:
    """Cue hands used for support when the person's setting does not include support."""
    validate_arm_setting(setting)
    if setting == "hands_support" or rep.get("arm_position") != "hands_support":
        return []
    return [{
        "feature": "arm_position", "issue": "hands_used_for_support",
        "support_type": rep.get("arm_support_type"), "arm_setting": setting,
        "joint_ids": [13, 14, 15, 16], "source": "arm_position_check", "cue": SUPPORT_CUE,
    }]


def arm_position_changed(rep: dict, calibration: list[dict]) -> bool:
    """True when this rep used the hands differently from its references, so form comparison is unfair."""
    support = _uses_support(rep.get("arm_position"))
    references = {_uses_support(row.get("arm_position")) for row in calibration}
    return support is not None and None not in references and references != {support}
