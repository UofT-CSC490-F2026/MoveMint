"""Map adverse feature contributions to measurement chains, without causal claims."""

import math
from data_pipeline.shared.movement_features import SPECS


DEFAULT_JOINT_FLAG_THRESHOLD = 0.5
JOINT_NAMES = {
    11: "left_shoulder", 12: "right_shoulder",
    23: "left_hip", 24: "right_hip", 25: "left_knee", 26: "right_knee",
    27: "left_ankle", 28: "right_ankle",
}
JOINT_NAMES.update({13: "left_elbow", 14: "right_elbow", 15: "left_wrist", 16: "right_wrist",
                    29: "left_heel", 30: "right_heel", 31: "left_foot_index", 32: "right_foot_index"})
LEG_CHAINS = {"left": (23, 25, 27), "right": (24, 26, 28)}
FEATURE_GROUPS = {
    "knee_rom_ratio_to_baseline": "knee_range",
    "knee_rom_pct_of_person_max": "knee_range",
    "knee_peak_velocity_norm": "knee_movement_speed",
    "trunk_lean_delta_deg": "trunk_lean",
    "knee_asymmetry_delta_deg": "knee_asymmetry",
    "stance_width_shift": "stance_width",
    "arm_position_shift": "arm_position",
}
GROUP_JOINTS = {"trunk_lean": (11, 12, 23, 24), "stance_width": (23, 24, 27, 28),
                "arm_position": (11, 12, 13, 14, 15, 16)}


def validate_joint_flag_threshold(threshold: float) -> float:
    """Threshold units are adverse contributions to log odds, not probabilities."""
    if isinstance(threshold, bool):
        raise ValueError("joint_flag_threshold must be a finite nonnegative number")
    threshold = float(threshold)
    if not math.isfinite(threshold) or threshold < 0:
        raise ValueError("joint_flag_threshold must be a finite nonnegative number")
    return threshold


def flag_joints(evidence: list[dict], *, predicted_correct: bool,
                threshold: float = DEFAULT_JOINT_FLAG_THRESHOLD,
                signal_leg: str = "both") -> dict:
    """Flag every observed feature with adverse contribution strictly above threshold.

    A chain means the joints used by that measurement; aggregate knee features
    cannot determine which of those joints, or which side, caused an error.
    Related features share a group and use the maximum score, avoiding an inflated
    sum for correlated range-of-motion features. Separate groups can overlap.
    """
    threshold = validate_joint_flag_threshold(threshold)
    if signal_leg not in ("both", "left", "right"):
        raise ValueError("signal_leg must be both, left or right")
    result = {"joint_flag_threshold": threshold, "flagged_joint_ids": [],
              "flagged_joints": [], "flagged_joint_groups": [],
              "unlocalized_flags": []}
    if predicted_correct:
        return result
    chains = LEG_CHAINS[signal_leg] if signal_leg != "both" else (23, 24, 25, 26, 27, 28)
    groups = {}
    for item in evidence:
        score = -float(item["contribution_to_correct_log_odds"])
        if not math.isfinite(score) or score <= threshold:
            continue
        feature = item["feature"]
        finding = {**item, "incorrectness_contribution": score}
        if feature == "rep_duration_ratio_to_baseline" or (feature in SPECS and not SPECS[feature][2]):
            result["unlocalized_flags"].append(finding)
            continue
        group_name = feature if feature in SPECS else FEATURE_GROUPS.get(feature)
        if group_name is None:
            continue
        if group_name == "knee_asymmetry" and signal_leg != "both":
            continue  # Asymmetry cannot be localized from a one-leg measurement.
        joints = SPECS[feature][2] if feature in SPECS else GROUP_JOINTS.get(group_name, chains)
        side = (feature.split("_")[0] if feature.startswith(("left_", "right_")) else "both_or_unresolved") if feature in SPECS else ("both_or_unresolved" if group_name in GROUP_JOINTS or signal_leg == "both" else signal_leg)
        group = groups.setdefault(group_name, {
            "group": group_name, "joint_ids": list(joints),
            "localization": "measurement_chain",
            "side": side,
            "score": 0.0, "supporting_features": [], "descriptions": [],
        })
        group["score"] = max(group["score"], score)
        group["supporting_features"].append(finding)
        comparison = finding.get("comparison")
        if comparison is not None:
            group["descriptions"].append(comparison["description"])
    ordered_groups = sorted(groups.values(), key=lambda group: (-group["score"], group["group"]))
    joints = {}
    for group in ordered_groups:
        for joint_id in group["joint_ids"]:
            joint = joints.setdefault(joint_id, {
                "joint_id": joint_id, "name": JOINT_NAMES[joint_id],
                "score": 0.0, "groups": [],
            })
            joint["score"] = max(joint["score"], group["score"])
            joint["groups"].append(group["group"])
    result["flagged_joint_groups"] = ordered_groups
    result["flagged_joint_ids"] = sorted(joints)
    result["flagged_joints"] = [joints[joint_id] for joint_id in sorted(joints)]
    return result
