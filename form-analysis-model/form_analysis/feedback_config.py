"""Optional feedback configuration; credentials never appear in repr output."""

from dataclasses import dataclass, field
import math
import os
from pathlib import Path

from .errors import FeedbackError
from .paths import PACKAGE_ROOT

DEFAULT_ENV = PACKAGE_ROOT / ".env"
DEFAULT_MODEL = "gpt-5.6-luna"


@dataclass(frozen=True)
class FeedbackConfig:
    api_key: str = field(default="", repr=False)
    model: str = DEFAULT_MODEL
    reasoning_effort: str = "none"
    max_output_tokens: int = 768
    timeout_seconds: float = 30

    def __post_init__(self) -> None:
        if not self.model.strip():
            raise ValueError("OPENAI_MODEL must not be empty")
        if self.reasoning_effort not in ("none", "minimal", "low", "medium", "high", "xhigh", "max"):
            raise ValueError("unsupported OPENAI_REASONING_EFFORT")
        if self.max_output_tokens < 128 or not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("LLM output limit must be >= 128 and timeout must be positive and finite")

    @classmethod
    def load(cls, path: Path = DEFAULT_ENV, *, environ: dict[str, str] | None = None) -> "FeedbackConfig":
        from dotenv import dotenv_values

        values = dict(dotenv_values(path, interpolate=False)) if path.exists() else {}
        values.update(os.environ if environ is None else environ)
        try:
            return cls(
                api_key=values.get("OPENAI_API_KEY") or "",
                model=values.get("OPENAI_MODEL", DEFAULT_MODEL) or "",
                reasoning_effort=values.get("OPENAI_REASONING_EFFORT", "none") or "",
                max_output_tokens=int(values.get("OPENAI_MAX_OUTPUT_TOKENS", "768")),
                timeout_seconds=float(values.get("OPENAI_TIMEOUT_SECONDS", "30")),
            )
        except (TypeError, ValueError):
            raise FeedbackError("Invalid LLM configuration; check model, reasoning effort, token limit and timeout.") from None
