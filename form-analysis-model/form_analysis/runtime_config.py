"""Local feedback settings, with process environment taking precedence."""

import os
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_ENV = Path(__file__).resolve().parents[1] / ".env"


def feedback_settings(path=None, *, environ=None):
    path = DEFAULT_ENV if path is None else path
    values = dict(dotenv_values(path, interpolate=False)) if Path(path).is_file() else {}
    values.update(os.environ if environ is None else environ)
    return values


def boolean_setting(values, name, default="false"):
    value = str(values.get(name, default)).strip().lower()
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be true or false")
    return value == "true"
