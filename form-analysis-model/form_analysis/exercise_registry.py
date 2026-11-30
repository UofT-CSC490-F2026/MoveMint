"""Trusted server model configuration, shared by local and deployed inference."""
import json
import os
from pathlib import Path

from .paths import PACKAGE_ROOT


def model_paths(environ=None):
    """Registry paths are relative to its file; env overrides are server-only.

    A deployment can mount its own registry/model directory without editing code.
    Existing per-exercise MODEL_PATH environment overrides remain supported.
    """
    env = os.environ if environ is None else environ
    registry = Path(env.get("FORM_EXERCISE_MODEL_REGISTRY") or PACKAGE_ROOT / "exercise_models.json")
    entries = json.loads(registry.read_text(encoding="utf-8"))
    if not isinstance(entries, dict) or any(not isinstance(k, str) or not isinstance(v, str) or not v for k, v in entries.items()):
        raise ValueError("Exercise model registry must map exercise IDs to model paths")
    result = {}
    for exercise, configured in entries.items():
        override = env.get(exercise.upper() + "_MODEL_PATH")
        path = Path(override or configured)
        result[exercise] = path if path.is_absolute() or override else registry.parent / path
    return result
