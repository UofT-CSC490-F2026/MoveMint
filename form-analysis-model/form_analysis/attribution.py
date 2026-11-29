"""Explain classifier inputs without interpreting effects as physical mistakes."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline

from data_pipeline.shared.movement_features import VERSION as MOVEMENT_INPUT_VERSION


@dataclass(frozen=True)
class Attribution:
    method: str
    evidence: list[dict]
    note: str

    @property
    def supported(self) -> bool:
        return self.method != "unsupported_model"


def _logit(probability):
    probability = np.clip(probability, 1e-9, 1 - 1e-9)
    return np.log(probability / (1 - probability))


def _replacement_effects(
    estimator: Pipeline,
    transformed: np.ndarray,
    probability: float,
    reference: np.ndarray | float = 0.0,
) -> np.ndarray:
    """Replace one standardized input at a time, holding all others fixed."""
    replacements = np.tile(transformed, (len(transformed), 1))
    np.fill_diagonal(replacements, reference)
    alternate = estimator.named_steps["classifier"].predict_proba(replacements)[:, 1]
    return _logit(probability) - _logit(alternate)


def explain_prediction(
    estimator: Pipeline,
    frame: pd.DataFrame,
    *,
    model_name: str,
    input_version: str,
    probability_correct: float,
    tree_attribution_enabled: bool = False,
    reference_frame: pd.DataFrame | None = None,
) -> Attribution:
    """Return ordered effects for observed inputs; never explain imputed joints."""
    replacement_note = (
        "Feature replacement effects describe sensitivity to replacing one input with its training mean. "
        "They are not additive, causal, calibrated confidence, or validated mistake types."
    )
    if model_name == "logistic":
        transformed = estimator[:-1].transform(frame)[0]
        effects = transformed * estimator.named_steps["classifier"].coef_[0]
        method = "additive_logistic"
        note = "Feature contributions describe the model decision, not a diagnosis or a validated mistake type."
    elif tree_attribution_enabled:
        if reference_frame is None:
            raise ValueError("Tree coaching attribution requires a personal reference profile")
        transformed = estimator[:-1].transform(frame)[0]
        reference = estimator[:-1].transform(reference_frame)[0]
        effects = _replacement_effects(estimator, transformed, probability_correct, reference)
        method = "person_reference_replacement"
        note = (
            "Feature replacement effects compare one input with the person's reference profile while holding others fixed. "
            "They are not additive, causal, calibrated confidence, or validated mistake types."
        )
    elif input_version == MOVEMENT_INPUT_VERSION:
        transformed = estimator[:-1].transform(frame)[0]
        effects = _replacement_effects(estimator, transformed, probability_correct)
        method = "single_feature_replacement"
        note = replacement_note
    else:
        return Attribution("unsupported_model", [], replacement_note)

    values = frame.to_numpy(dtype=float)[0]
    evidence = [
        {
            "feature": frame.columns[index],
            "value": float(values[index]),
            "contribution_to_correct_log_odds": float(effects[index]),
        }
        for index in np.argsort(np.abs(effects))[::-1]
        if np.isfinite(values[index])
        and (not tree_attribution_enabled or np.isfinite(reference_frame.iloc[0, index]))
    ]
    return Attribution(method, evidence, note)
