"""Coordinate session assessment and deferred coaching at the demo boundary."""

from collections.abc import Callable
import logging
from pathlib import Path
from typing import Protocol

from a2.pipelines.shared.movement_features import FEATURES as MOVEMENT_FEATURES

from .arm_checks import (
    arm_position_changed, arm_rule_applies, check_arm_position, reference_arm_status, validate_arm_setting,
)
from .artifacts import load_model
from .contracts import exercise_metadata, movement_events, rep_key
from .errors import FeedbackError
from .joint_flags import DEFAULT_JOINT_FLAG_THRESHOLD, validate_joint_flag_threshold
from .paths import DEFAULT_MODEL_PATH
from .references import REFERENCE_REPS, reference_eligible, reference_order, select_references
from .session_data import load_session_features

LOGGER = logging.getLogger(__name__)
FeedbackGenerator = Callable[[dict], dict]

# Keep these reference helpers available to existing demo/replay integrations.
__all__ = [
    "DEFAULT_MODEL_PATH", "DemoAnalysis", "REFERENCE_REPS",
    "reference_eligible", "reference_order", "select_references",
]


class AssessmentModel(Protocol):
    """The inference capability required by the demo, independent of estimator type."""

    def predict(
        self, rep: dict, calibration: list[dict], *, joint_flag_threshold: float
    ) -> dict: ...


class DemoAnalysis:
    """Load once, assess locally, and defer optional network feedback."""

    def __init__(
        self,
        model_path: Path = DEFAULT_MODEL_PATH,
        *,
        model: AssessmentModel | None = None,
        feedback_generator: FeedbackGenerator | None = None,
    ):
        self.model = model
        self.error = None
        self.feedback_generator = feedback_generator
        if self.model is None:
            try:
                self.model = load_model(model_path)
            except Exception as error:
                # Loading pickle artifacts is a service boundary: preserve demo
                # availability while keeping filesystem/configuration details local.
                LOGGER.warning("Form model unavailable (%s)", type(error).__name__)
                self.error = (
                    "Form model unavailable. Train a candidate or start the backend "
                    "with --form-model pointing to its model.joblib."
                )

    def settings(self) -> dict:
        return {
            "status": "ready" if self.model is not None else "unavailable",
            "model_input_version": getattr(self.model, "model_input_version", None),
            "untrained_features": list(getattr(self.model, "untrained_features", ())),
            "error": self.error,
            "reference_reps_required": REFERENCE_REPS,
            "joint_flag_threshold": DEFAULT_JOINT_FLAG_THRESHOLD,
            "llm_enabled": True,
        }

    def assess(
        self,
        summary: dict,
        gold_paths: dict,
        sources: dict,
        *,
        joint_flag_threshold: float = DEFAULT_JOINT_FLAG_THRESHOLD,
        llm: bool = True,
        arm_setting: str | None = None,
    ) -> None:
        """Attach full-precision assessments using disjoint chronological references.

        arm_setting is the person's chosen arm position; None leaves arm checks off.
        """
        threshold = validate_joint_flag_threshold(joint_flag_threshold)
        if arm_setting is not None:
            validate_arm_setting(arm_setting)
        rows = load_session_features(gold_paths)
        current = [row for row in rows if row["recording_id"] == summary["recording_id"]]
        if current and not arm_rule_applies(current[0]):
            arm_setting = None  # the arm setting only applies to sit-to-stand
        view = summary.get("camera_view", current[0].get("camera_view") if current else None)
        references = select_references(rows, sources, summary["participant_id"], view)
        by_index = {row["rep_index"]: row for row in current}
        summary["form_analysis"] = {
            **self.settings(),
            "reference_reps_used": len(references),
            "joint_flag_threshold": threshold,
            "llm_enabled": llm,
            "reference_scope": "participant_and_camera_view",
            "arm_setting": arm_setting,
            "reference_arm_status": (None if arm_setting is None
                                     else reference_arm_status(references, arm_setting)),
        }
        for rep in summary["reps"]:
            row = by_index[rep["rep_index"]]
            assessment = self._assess_rep(
                row, references, sources, threshold=threshold, llm=llm, arm_setting=arm_setting
            )
            if row.get("exercise_id"):
                assessment.setdefault("exercise_id", row["exercise_id"])
                assessment.setdefault("exercise", exercise_metadata(row))
            rep["assessment"] = assessment
            self._attach_movement_observations(rep, row)

    def _assess_rep(
        self,
        row: dict,
        references: list[dict],
        sources: dict,
        *,
        threshold: float,
        llm: bool,
        arm_setting: str | None = None,
    ) -> dict:
        if self.model is None:
            return {"status": "unavailable", "message": self.error}
        if row.get("calibration_status") != "ok" or not row["is_usable"]:
            return {
                "status": "insufficient_data",
                "message": "This rep could not be assessed because camera calibration or movement tracking was unreliable.",
            }
        if rep_key(row) in {rep_key(reference) for reference in references}:
            return {
                "status": "calibration_reference",
                "message": "This movement rep is reserved as a reference and is not scored.",
            }
        if len(references) < REFERENCE_REPS:
            return {
                "status": "awaiting_reference",
                "message": "Three usable movement reference reps are needed before assessment.",
            }
        if reference_order(row, sources) <= reference_order(references[-1], sources):
            return {
                "status": "insufficient_data",
                "message": "This rep preceded completion of the movement reference set.",
            }

        if not arm_rule_applies(row):
            arm_setting = None
        arm_status = None if arm_setting is None else reference_arm_status(references, arm_setting)
        if arm_status in ("mixed", "different_from_setting"):
            return {
                "status": "reference_arm_mismatch", "reference_arm_status": arm_status,
                "message": ("Your reference reps did not all use your chosen arm position. Reset references "
                            "and record three reps with that arm position."),
            }
        arm_findings = [] if arm_setting is None else check_arm_position(row, arm_setting)
        if arm_setting is not None and arm_position_changed(row, references):
            # Pushing with the hands changes trunk lean and speed, so form is not compared.
            return {
                "status": "arm_position_changed", "arm_findings": arm_findings,
                "needs_review": bool(arm_findings),
                "message": "This rep used your hands differently from your reference reps, so its form was not compared.",
            }
        try:
            assessment = self.model.predict(row, references, joint_flag_threshold=threshold)
        except (ValueError, TypeError, KeyError):
            return {
                "status": "insufficient_data",
                "message": "Required movement measurements or reference values were unavailable.",
            }
        if arm_setting is not None:
            assessment["arm_findings"] = arm_findings
        if arm_findings:
            assessment["needs_review"] = True
        if assessment["status"] == "assessed" and llm:
            assessment["llm_feedback"] = {"status": "pending"}
        return assessment

    @staticmethod
    def _attach_movement_observations(rep: dict, row: dict) -> None:
        # Keep observations for references and unassessable reps too.
        if "movement_feature_version" in row:
            rep["movement_measurements"] = {
                name: row.get(name) for name in MOVEMENT_FEATURES
            }
            rep["movement_events"] = movement_events(row)
        if "arm_position_version" in row:
            rep["arm_position"] = row.get("arm_position")
            rep["arm_support_type"] = row.get("arm_support_type")

    def complete_feedback(self, summary: dict) -> None:
        """Generate only pending feedback; completed results stay cached in the summary."""
        from .llm_feedback import generate_feedback

        generator = self.feedback_generator or generate_feedback
        for rep in summary["reps"]:
            assessment = rep.get("assessment", {})
            if assessment.get("llm_feedback", {}).get("status") != "pending":
                continue
            assessment["llm_feedback"] = self._generate_feedback(assessment, generator)

    @staticmethod
    def _generate_feedback(assessment: dict, generator: FeedbackGenerator) -> dict:
        try:
            return generator(assessment)
        except ImportError:
            message = "AI feedback dependencies are missing. Install form-analysis-model/requirements-llm.txt on the backend."
        except FeedbackError as error:
            message = str(error)
        except Exception as error:
            LOGGER.warning("Unexpected feedback failure (%s)", type(error).__name__)
            message = "AI feedback could not be generated. The movement assessment is still available."
        return {"status": "error", "message": message}
