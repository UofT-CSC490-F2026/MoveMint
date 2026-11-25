"""Coordinate optional coaching with lazy SDK loading and bounded retries.

Existing imports are re-exported here for CLI and integration compatibility.
Pure validation, configuration and prompt text live in their own modules.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openai import OpenAI
    from openai.types.responses import Response

from .errors import FeedbackError
from .feedback_config import DEFAULT_ENV, DEFAULT_MODEL, FeedbackConfig
from .feedback_prompt import INSTRUCTIONS, PROMPT_VERSION
from .feedback_validation import grounding_pattern, response_schema, validate_response
from .findings import collect_findings, collect_observed_comparisons, exercise_context

__all__ = [
    "DEFAULT_ENV", "DEFAULT_MODEL", "FeedbackConfig", "FeedbackError",
    "INSTRUCTIONS", "PROMPT_VERSION", "collect_findings",
    "collect_observed_comparisons", "exercise_context", "generate_feedback",
    "grounding_pattern", "response_schema", "validate_response",
]

MAX_RESPONSE_ATTEMPTS = 2


def _select_findings(prediction: dict) -> tuple[list[dict], str]:
    assessed = prediction.get("status") == "assessed"
    needs_coaching = (not prediction.get("predicted_correct") or prediction.get("movement_findings")
                      or prediction.get("pace_findings"))
    findings = collect_findings(prediction) if assessed and needs_coaching else []
    sources = {source for finding in findings for source in finding["sources"]}
    if {"reference_relative_check", "model_attribution"} <= sources:
        basis = "combined_findings"
    elif "reference_relative_check" in sources:
        basis = "movement_checks"
    else:
        basis = "thresholded_findings"
    if assessed and not findings and prediction.get("feedback_mode") == "observed_measurements":
        return collect_observed_comparisons(prediction), "measurement_comparisons"
    return findings, basis


def _local_feedback(status: str, correct: bool | None) -> dict:
    if status == "insufficient_data":
        summary = "There is not enough reliable movement data to assess this rep."
    elif correct:
        summary = "Keep practising a smooth, comfortable movement."
    else:
        summary = "There is not enough detail to offer a useful coaching cue for this rep."
    return {
        "status": "local", "model": None, "summary": summary, "feedback": [],
        "findings": [], "prompt_version": PROMPT_VERSION,
    }


def _request_feedback(client: OpenAI, config: FeedbackConfig, payload: dict) -> tuple[dict, Response]:
    """Retry invalid coaching once; refusals and incomplete responses fail directly."""
    findings = payload["findings"]
    schema = response_schema([item["finding_id"] for item in findings])
    for attempt in range(MAX_RESPONSE_ATTEMPTS):
        response = client.responses.create(
            model=config.model, instructions=INSTRUCTIONS,
            input=json.dumps(payload, allow_nan=False),
            text={"format": {"type": "json_schema", "name": "movement_feedback",
                             "strict": True, "schema": schema}},
            reasoning={"effort": config.reasoning_effort},
            max_output_tokens=config.max_output_tokens, store=False,
        )
        if response.status != "completed" or not response.output_text:
            raise FeedbackError("LLM feedback was refused, incomplete or empty; no feedback was accepted.")
        try:
            return validate_response(response.output_text, findings), response
        except FeedbackError as error:
            if attempt == MAX_RESPONSE_ATTEMPTS - 1:
                raise
            payload = {**payload, "retry_instruction": str(error)}
    raise AssertionError("Feedback requests must return or raise within the retry limit")


def generate_feedback(
    prediction: dict,
    config: FeedbackConfig | None = None,
    *,
    client: OpenAI | None = None,
) -> dict:
    """Explain a prediction; simple outcomes stay local and require no API key."""
    status = prediction.get("status")
    correct = prediction.get("predicted_correct")
    if status not in ("assessed", "insufficient_data"):
        raise FeedbackError("Expected a form-analysis prediction with assessed or insufficient_data status.")
    if status == "assessed" and type(correct) is not bool:
        raise FeedbackError("An assessed prediction must include boolean predicted_correct.")
    findings, basis = _select_findings(prediction)
    if not findings:
        return _local_feedback(status, correct)
    exercise = exercise_context(prediction)
    config = config or FeedbackConfig.load()
    from openai import OpenAI, OpenAIError

    if client is None and not config.api_key.strip():
        raise FeedbackError("Set OPENAI_API_KEY in form-analysis-model/.env or your process environment.")
    owned_client = client is None
    if owned_client:
        client = OpenAI(api_key=config.api_key, timeout=config.timeout_seconds, max_retries=1)
    try:
        payload = {"exercise": exercise, "predicted_correct": correct, "feedback_basis": basis, "findings": findings}
        parsed, response = _request_feedback(client, config, payload)
        usage = response.usage
        return {"status": "generated", "model": response.model, "prompt_version": PROMPT_VERSION,
                "feedback_basis": basis,
                **parsed, "feedback": [], "exercise": exercise, "findings": findings,
                "usage": {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens} if usage else None}
    except OpenAIError:
        raise FeedbackError("OpenAI request failed. Check API credentials, model access, connectivity and API limits.") from None
    finally:
        if owned_client:
            client.close()
