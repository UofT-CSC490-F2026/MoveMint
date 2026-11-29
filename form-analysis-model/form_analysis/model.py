"""Small tabular classifiers and conservative, measurement-based prediction output."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline

from data_pipeline.shared.movement_features import VERSION as MOVEMENT_INPUT_VERSION

from .attribution import explain_prediction
from .acceptance_gate import AcceptanceGate
from .contracts import LEGACY_INPUT_VERSION, REQUIRED_FEATURES, exercise_metadata, movement_events
from .data import FEATURES, MOVEMENT_REFERENCES, SHIFT_FEATURES, calibrated_rep, reference_feature_values, relative_movement
from .comparisons import add_comparisons
from .estimators import MODEL_NAMES, fit_estimator, make_estimator, validate_synthetic_weight
from .joint_flags import DEFAULT_JOINT_FLAG_THRESHOLD, flag_joints, validate_joint_flag_threshold
from .movement_checks import check_movement
from .pace_checks import MIN_DURATION_RATIO, check_pace


# Preserve established imports and FormModel's pickle path.
__all__ = ["FormModel", "MODEL_NAMES", "fit_estimator", "make_estimator", "validate_synthetic_weight"]


def _has_required_signals(row: dict, features: tuple, input_version: str) -> bool:
    required = np.array([row.get(name) for name in REQUIRED_FEATURES if name in features], dtype=float)
    if not np.isfinite(required).all():
        return False
    if input_version != MOVEMENT_INPUT_VERSION:
        return True
    extra_features = tuple(name for name in features if name not in FEATURES)
    if set(extra_features) <= set(SHIFT_FEATURES):
        # Hidden feet or arms leave a shift unknown; it is imputed, not a reason to skip the rep.
        return row.get("movement_feature_version") == MOVEMENT_INPUT_VERSION
    extra_values = np.array([row.get(name) for name in extra_features], dtype=float)
    return (row.get("movement_feature_version") == MOVEMENT_INPUT_VERSION
            and all(name in row for name in extra_features)
            and bool(np.isfinite(extra_values).any()))


@dataclass
class FormModel:
    """Saved estimator with a versioned input contract; no label inputs at inference."""

    name: str
    estimator: Pipeline
    feature_set_version: str = "fs_v1"
    threshold: float = 0.5
    input_features: tuple[str, ...] = FEATURES
    model_input_version: str = LEGACY_INPUT_VERSION
    untrained_features: tuple[str, ...] = ()
    # Explicit opt-in keeps old tree artifacts' explanation contract unchanged.
    tree_attribution_enabled: bool = False
    pace_checks_enabled: bool = False
    pace_minimum_duration_ratio: float = MIN_DURATION_RATIO
    # Artifacts saved before this field existed used raw movement measurements.
    movement_reference: str = "raw"
    acceptance_gate: AcceptanceGate | None = None

    def predict(self, rep: dict, calibration: list[dict], *,
                joint_flag_threshold: float = DEFAULT_JOINT_FLAG_THRESHOLD,
                classification_only: bool = False) -> dict:
        joint_flag_threshold = validate_joint_flag_threshold(joint_flag_threshold)
        empty_flags = flag_joints([], predicted_correct=True, threshold=joint_flag_threshold)
        if self.movement_reference not in MOVEMENT_REFERENCES:
            raise ValueError(f"movement_reference must be one of {MOVEMENT_REFERENCES}")
        row = calibrated_rep(rep, calibration)
        relative = self.movement_reference == "person_relative"
        scored = relative_movement(row, calibration) if relative else row
        features = self.input_features
        values = np.array([[scored.get(name) for name in features]], dtype=float)
        # Missing asymmetry is expected with a hidden leg, but key movement signals are required.
        if not _has_required_signals(scored, features, self.model_input_version):
            return {"status": "insufficient_data", "predicted_correct": None,
                    "probability_correct": None, "corrections": [],
                    **empty_flags, "joint_flagging_status": "insufficient_data",
                    "message": "There is not enough reliable movement data to assess this rep."}
        frame = pd.DataFrame(values, columns=features)
        probability = float(self.estimator.predict_proba(frame)[0, 1])
        classifier_correct = probability >= self.threshold
        gate = self.acceptance_gate
        if gate is not None and not set(gate.features) <= set(features):
            raise ValueError("acceptance gate features must be a subset of model inputs")
        gate_result = (gate.assess([scored.get(f) for f in gate.features]) if gate is not None else
                       {"enabled": False, "passed": None, "reasons": []})
        correct = classifier_correct and (gate is None or gate_result["passed"])
        decision = {"classifier_predicted_correct": bool(classifier_correct),
                    "acceptance_gate": gate_result,
                    "heuristic_review_required": bool(classifier_correct and gate is not None and not gate_result["passed"])}
        if decision["heuristic_review_required"]:
            decision["heuristic_review_status"] = "pending"
        if classification_only:
            return {"status": "assessed", "predicted_correct": bool(correct),
                    "probability_correct": probability, "threshold": self.threshold,
                    "needs_review": not bool(correct), "exercise_id": rep["exercise_id"],
                    "model_input_version": self.model_input_version,
                    "evidence": [], "corrections": [], **empty_flags, **decision}
        reference_frame = None
        if self.tree_attribution_enabled:
            reference = reference_feature_values(calibration)
            if relative:
                reference = relative_movement(reference, calibration)
            reference_frame = pd.DataFrame(
                [[reference.get(name) for name in features]], columns=features, dtype=float,
            )
        attribution = explain_prediction(
            self.estimator, frame, model_name=self.name,
            input_version=self.model_input_version, probability_correct=probability,
            tree_attribution_enabled=self.tree_attribution_enabled,
            reference_frame=reference_frame,
        )
        evidence = add_comparisons(attribution.evidence, row, calibration)
        # A novelty veto does not turn classifier attribution into evidence of a
        # particular joint error. The heuristic resolves unfamiliar movements.
        flags = flag_joints(evidence, predicted_correct=bool(classifier_correct), threshold=joint_flag_threshold,
                            signal_leg=rep.get("signal_leg", "both"))
        movement_findings = check_movement(rep, calibration)
        pace_findings = (check_pace(rep, calibration, minimum_duration_ratio=self.pace_minimum_duration_ratio)
                         if self.pace_checks_enabled else [])
        events = movement_events(rep)
        for group in flags["flagged_joint_groups"]:
            names = {item["feature"] for item in group["supporting_features"]}
            group["measurement_events"] = [event for event in events if event["feature"] in names]
        return {
            "status": "assessed", "predicted_correct": bool(correct),
            "exercise_id": rep["exercise_id"],
            "exercise": exercise_metadata(rep),
            "probability_correct": probability, "threshold": self.threshold,
            "needs_review": not bool(correct) or bool(movement_findings) or bool(pace_findings),
            "form_needs_review": not bool(correct) or bool(movement_findings),
            "pace_needs_review": bool(pace_findings),
            "movement_findings": movement_findings,
            "pace_findings": pace_findings,
            "movement_check_note": "Prototype checks compare knee depth, extension and range with three reference reps; they do not confirm chair contact or a clinical error.",
            "message": ("This rep is outside the model's supported good examples and needs heuristic review."
                        if gate is not None and not gate_result["passed"] else
                        "This rep resembles the correctly performed reps in the training data."
                        if correct else "This rep differs from the correctly performed reps in the training data. "
                        "The model cannot yet identify a specific correction."),
            "evidence": evidence, "corrections": [],
            "model_input_version": self.model_input_version,
            "movement_reference": self.movement_reference,
            "input_features": list(features),
            "missing_features": [name for i, name in enumerate(features) if not np.isfinite(values[0,i])],
            "untrained_features": list(self.untrained_features),
            "movement_measurements": {name: row.get(name) for name in features if name not in FEATURES},
            "movement_events": events,
            "attribution_method": attribution.method,
            **flags,
            "joint_flagging_status": "available" if attribution.supported else "unsupported_model",
            "joint_flagging_note": "Flagged joints belong to the measurement chains supporting an incorrect prediction; individual causal joints and mistake types are unresolved.",
            "evidence_note": attribution.note,
            **decision,
        }

    def predict_correctness(self, rep: dict, calibration: list[dict], *, joint_flag_threshold=.5):
        """Same classifier, without attribution or the legacy feedback checks."""
        return self.predict(rep, calibration, joint_flag_threshold=joint_flag_threshold, classification_only=True)
