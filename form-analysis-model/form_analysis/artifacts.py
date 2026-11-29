"""Load trusted local artifacts through one version/type check."""

from pathlib import Path

import joblib

from data_pipeline.shared.gold_schema import FEATURE_SET_VERSION

from .model import FormModel


def load_model(path: str | Path) -> FormModel:
    """Load a trusted pickle artifact; never use this with untrusted uploads."""
    candidate = joblib.load(path)
    if not isinstance(candidate, FormModel) or candidate.feature_set_version != FEATURE_SET_VERSION:
        raise ValueError("unsupported model artifact")
    return candidate
