"""Validate response shape, brevity, finding references and grounded wording."""

import json
import re

from .errors import FeedbackError


def response_schema(finding_ids: list[str]) -> dict:
    return {"type": "object", "additionalProperties": False,
            "required": ["summary", "finding_ids"], "properties": {
                "summary": {"type": "string"},
                "finding_ids": {"type": "array", "items": {"type": "string", "enum": finding_ids}},
            }}


def validate_response(text: str, findings: list[dict]) -> dict:
    """Accept concise coaching with a traceable subset of the input findings."""
    try:
        parsed = json.loads(text)
        if not isinstance(parsed, dict) or set(parsed) != {"summary", "finding_ids"}:
            raise ValueError
        summary, ids = parsed["summary"], parsed["finding_ids"]
        if not isinstance(summary, str) or not summary.strip():
            raise ValueError
        summary = summary.strip()
        if (len(summary.split()) > 45 or len(summary) > 350
                or re.search(r"[\d%\u00b0\n\r]", summary)
                or re.search(r"\b(calibrat\w*|references?|baselines?|classifier|dimensionless|ROM|degrees?|milliseconds?|percent(?:age)?|associations?|causality)\b", summary, re.I)
                or len([part for part in re.split(r"[.!?]+", summary) if part.strip()]) > 2
                or summary.startswith(("-", "*", "\u2022"))):
            raise ValueError
        known = {item["finding_id"] for item in findings}
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 2
                or any(not isinstance(i, str) or i not in known for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        raise FeedbackError("LLM feedback must be one or two brief coaching sentences without numbers, with valid finding references.") from None
    for finding in findings:
        if finding["finding_id"] not in ids:
            continue
        pattern = grounding_pattern(finding.get("feature", ""))
        if pattern and not re.search(pattern, summary, re.I):
            raise FeedbackError("Coaching must address the cited movement finding; generic pace or support advice is insufficient.")
    return {"summary": summary, "finding_ids": ids}


def grounding_pattern(feature: str) -> str | None:
    """Reject known generic substitutions; this is not full semantic validation."""
    if feature == "rep_duration_ratio_to_baseline":
        return r"\b(pace|rhythm|time|stead\w*|unhurried|slow\w*|smooth\w*|rush\w*|pause\w*|control\w*)\b"
    if feature == "knee_angle_min_deg":
        return r"\b(sit(?:ting)?|lower(?:ing)?|bend(?:ing)?|bent)\b"
    if feature == "knee_angle_max_deg" or feature == "standing_knee_deg":
        return r"\b(straighten\w*|extend\w*|tall|upright|finish\w*|stand\w*)\b"
    if "knee_rom" in feature:
        return r"\b(fuller|bend\w*|bent|straighten\w*|extend\w*|sit\w*|stand\w*|range)\b"
    if "asymmetry" in feature:
        return r"\b(even\w*|together|both|level|same)\b"
    if "trunk" in feature:
        return r"\b(chest|body|lean\w*|upright|shoulder\w*|back|tall)\b"
    if "heel" in feature or "foot" in feature or "stance" in feature:
        return r"\b(heel\w*|feet|foot|stance|toes?)\b"
    if "arm" in feature or "hand" in feature:
        return r"\b(arm\w*|hand\w*|wrist\w*|elbow\w*)\b"
    return None
