"""Validate and sanitize measured findings before external coaching requests."""

from collections.abc import Iterator
import math
import re

from .comparisons import COMPARISONS
from .errors import FeedbackError

NUMERIC_FIELDS = (
    "observed_value", "reference_value", "signed_difference",
    "absolute_difference", "percent_difference",
)
COMPARISON_DIRECTIONS = frozenset({"above_reference", "below_reference", "at_reference"})


def _records(value: object, message: str) -> list[dict]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise FeedbackError(message)
    return value


def _candidates(prediction: dict) -> Iterator[tuple[dict, list[int], str]]:
    if "findings" in prediction:
        for item in _records(prediction["findings"], "Findings must be a list of structured measurements."):
            yield item, item.get("joint_ids", []), "provided_measurement"
        return

    for item in _records(prediction.get("movement_findings", []), "Movement findings must be a list of structured measurements."):
        yield item, item.get("joint_ids", []), "reference_relative_check"
    for item in _records(prediction.get("pace_findings", []), "Pace findings must be a list of structured measurements."):
        yield item, [], "reference_relative_check"
    for group in _records(prediction.get("flagged_joint_groups", []), "Joint groups must be a list of structured groups."):
        for item in _records(group.get("supporting_features", []), "Supporting features must be structured measurements."):
            yield item, group.get("joint_ids", []), "model_attribution"
    for item in _records(prediction.get("unlocalized_flags", []), "Unlocalized flags must be structured measurements."):
        yield item, [], "model_attribution"


def _comparison_values(comparison: dict) -> dict:
    if comparison.get("direction") not in COMPARISON_DIRECTIONS:
        raise FeedbackError("Finding has an invalid comparison direction.")
    numeric = {}
    for key in NUMERIC_FIELDS:
        value = comparison.get(key)
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise FeedbackError("Finding contains an invalid numeric measurement.")
        numeric[key] = value
    return numeric


def _validate_units(comparison: dict) -> None:
    unit, kind = comparison.get("unit"), comparison.get("reference_kind")
    if not isinstance(unit, str) or not 1 <= len(unit) <= 48 or any(ord(char) < 32 for char in unit):
        raise FeedbackError("Finding has an invalid measurement unit.")
    if not isinstance(kind, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", kind):
        raise FeedbackError("Finding has an invalid reference kind.")


def _measurement_label(feature: str, item: dict) -> str:
    definition = COMPARISONS.get(feature)
    if definition:
        _, _, label, _, _ = definition
    else:
        label = item.get("measurement")
    if (not isinstance(label, str) or not label.strip() or len(label) > 160
            or any(ord(char) < 32 for char in label)):
        raise FeedbackError("New measurement features require a readable measurement label.")
    return label


def collect_findings(prediction: dict) -> list[dict]:
    """Return only approved measurement fields, excluding identity and raw poses."""
    findings, seen = [], {}
    for item, joints, source in _candidates(prediction):
        feature, comparison = item.get("feature"), item.get("comparison", {})
        if not isinstance(feature, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,95}", feature):
            raise FeedbackError("Finding feature must be a valid measurement identifier.")
        if not isinstance(comparison, dict):
            raise FeedbackError("Finding comparison must be a structured measurement.")
        if not comparison or comparison.get("direction") == "unavailable":
            continue
        numeric = _comparison_values(comparison)
        if numeric["observed_value"] is None or numeric["reference_value"] is None:
            continue
        _validate_units(comparison)
        if not isinstance(joints, (list, tuple)) or any(type(joint) is not int or not 0 <= joint <= 32 for joint in joints):
            raise FeedbackError("Finding contains an unsupported joint ID.")
        if feature in seen:
            existing = findings[seen[feature]]
            same_measurement = all(
                existing[key] == comparison.get(key)
                for key in ("observed_value", "reference_value", "direction", "unit", "reference_kind")
            ) and existing["joint_ids"] == sorted(set(joints))
            if same_measurement and source not in existing["sources"]:
                existing["sources"].append(source)
            continue
        findings.append({
            "finding_id": f"finding_{len(findings) + 1}",
            "feature": feature,
            "measurement": _measurement_label(feature, item),
            "joint_ids": sorted(set(joints)),
            "direction": comparison["direction"],
            "unit": comparison["unit"],
            "reference_kind": comparison["reference_kind"],
            "sources": [source],
            **numeric,
        })
        seen[feature] = len(findings) - 1
    return findings


def collect_observed_comparisons(prediction: dict) -> list[dict]:
    """Select observed measurements in caller order, excluding untrained inputs."""
    untrained = set(prediction.get("untrained_features", []))
    observed = _records(
        prediction.get("findings", prediction.get("evidence", [])),
        "Observed measurements must be a list of structured findings.",
    )
    selected = [item for item in observed if item.get("feature") not in untrained]
    return [
        {**finding, "sources": ["observation"]}
        for finding in collect_findings({"findings": selected})[:6]
    ]


def exercise_context(prediction: dict) -> dict:
    """Validate exercise metadata and strip fields unrelated to coaching."""
    context = prediction.get("exercise")
    if context is None:
        context = {"id": prediction.get("exercise_id")}
    if not isinstance(context, dict):
        raise FeedbackError("Exercise context must be an object.")
    exercise_id = context.get("id", prediction.get("exercise_id"))
    if not isinstance(exercise_id, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", exercise_id):
        raise FeedbackError("Provide a valid exercise ID for coaching feedback.")
    if prediction.get("exercise_id", exercise_id) != exercise_id:
        raise FeedbackError("Exercise context and exercise_id must agree.")
    name = context.get("name", exercise_id.replace("_", " ").capitalize())
    if not isinstance(name, str) or not name.strip() or len(name) > 160:
        raise FeedbackError("Provide a readable exercise name.")
    result = {"id": exercise_id, "name": name.strip()}
    for key in ("description", "instructions"):
        if key in context:
            value = context[key]
            if not isinstance(value, str) or len(value) > 2000:
                raise FeedbackError(f"Exercise {key} must be text of at most 2000 characters.")
            result[key] = value
    return result
