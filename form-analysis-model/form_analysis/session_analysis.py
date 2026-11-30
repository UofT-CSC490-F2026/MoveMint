"""Coordinate session assessment and deferred coaching at the session boundary."""

from collections.abc import Callable
from concurrent.futures import as_completed
from copy import deepcopy
from dataclasses import replace
import logging
import sys
from pathlib import Path
from typing import Protocol

from data_pipeline.shared.movement_features import FEATURES as MOVEMENT_FEATURES
from data_pipeline.adapters.frontend import analysis_payload

from .artifacts import load_model
from .arm_checks import arm_rule_applies, check_arm_position, reference_arm_status
from .contracts import exercise_metadata, movement_events, rep_key
from .errors import FeedbackError
from .feedback_runtime import FeedbackRuntime
from .joint_flags import DEFAULT_JOINT_FLAG_THRESHOLD, validate_joint_flag_threshold
from .paths import DEFAULT_MODEL_PATH, ROOT
from .model import FormModel
from .personal_gate import assess_personal_baseline
from .references import REFERENCE_REPS, reference_eligible, reference_order, select_references
from .session_data import load_session_features
from .runtime_config import feedback_settings, boolean_setting
from .stance_checks import stance_observation

LOGGER = logging.getLogger(__name__)
FeedbackGenerator = Callable[[dict], dict]

# Keep these reference helpers available to existing demo/replay integrations.
__all__ = [
    "DEFAULT_MODEL_PATH", "DemoAnalysis", "SessionAnalysis", "REFERENCE_REPS",
    "reference_eligible", "reference_order", "select_references",
]


class AssessmentModel(Protocol):
    """The inference capability required by the demo, independent of estimator type."""

    def predict(
        self, rep: dict, calibration: list[dict], *, joint_flag_threshold: float
    ) -> dict: ...


class SessionAnalysis:
    """Load once, assess locally, and defer optional network feedback."""

    def __init__(
        self,
        model_path: Path = DEFAULT_MODEL_PATH,
        *,
        model: AssessmentModel | None = None,
        feedback_generator: FeedbackGenerator | None = None,
        feedback_runtime: FeedbackRuntime | None = None,
        feedback_mode: str | None = None,
    ):
        self.model = model
        self.error = None
        self.feedback_generator = feedback_generator
        self.feedback_runtime = feedback_runtime or FeedbackRuntime()
        config = feedback_settings()
        self.feedback_mode = feedback_mode or str(config.get("FORM_FEEDBACK_MODE", "llm")).strip().lower()
        if self.feedback_mode not in ("llm", "heuristic"):
            raise ValueError("FORM_FEEDBACK_MODE must be llm or heuristic")
        self.heuristics = None
        self.heuristic_only = boolean_setting(config, "FORM_HEURISTIC_ONLY")
        self.baseline_gate_enabled = boolean_setting(config, "FORM_BASELINE_GATE_ENABLED", default="true")
        if self.heuristic_only and self.feedback_mode != "heuristic":
            raise ValueError("FORM_HEURISTIC_ONLY=true requires FORM_FEEDBACK_MODE=heuristic")
        self.fast_live_enabled = boolean_setting(config, "FORM_FAST_LIVE_ENABLED")
        if self.fast_live_enabled and self.feedback_mode != "heuristic":
            raise ValueError("FORM_FAST_LIVE_ENABLED=true requires FORM_FEEDBACK_MODE=heuristic")
        if self.feedback_mode == "heuristic":
            package = str(ROOT / "form-analysis-heuristic")
            if package not in sys.path:
                sys.path.insert(0, package)
            from form_heuristics import FeedbackEngine, Config
            self.heuristics = FeedbackEngine(Config.from_env(config))
        LOGGER.info("Feedback mode=%s fast_live_enabled=%s heuristic_only=%s", self.feedback_mode, self.fast_live_enabled, self.heuristic_only)
        self.exercise_models = {}
        self.exercise_errors = {}
        from .exercise_model import RECIPES
        self.exercise_recipes = RECIPES
        if not self.heuristic_only:
            import joblib
            from .exercise_model import ExerciseFormModel
            from .exercise_registry import model_paths
            for exercise_id, path in model_paths().items():
                try:
                    candidate = joblib.load(path)
                    if (not isinstance(candidate, ExerciseFormModel) or candidate.exercise_id != exercise_id
                            or candidate.input_version not in RECIPES[exercise_id]["gold_versions"]):
                        raise ValueError("Unsupported exercise artifact")
                    self.exercise_models[exercise_id] = candidate
                except Exception as error:
                    LOGGER.warning("%s model unavailable (%s)", exercise_id, type(error).__name__)
                    self.exercise_errors[exercise_id] = "The model for this exercise is unavailable."
        if self.model is None and not self.heuristic_only:
            try:
                self.model = load_model(model_path)
            except Exception as error:
                # Loading pickle artifacts is a service boundary: preserve service
                # availability while keeping filesystem/configuration details local.
                LOGGER.warning("Form model unavailable (%s)", type(error).__name__)
                self.error = (
                    "Form model unavailable. Configure the backend with a trained model.joblib artifact."
                )

    def settings(self, exercise_id=None) -> dict:
        result = {
            "status": "ready" if self.model is not None or self.heuristic_only else "unavailable",
            "model_input_version": getattr(self.model, "model_input_version", None),
            "untrained_features": list(getattr(self.model, "untrained_features", ())),
            "error": self.error,
            "reference_reps_required": 0 if self.heuristic_only else REFERENCE_REPS,
            "joint_flag_threshold": DEFAULT_JOINT_FLAG_THRESHOLD,
            "llm_enabled": self.feedback_mode == "llm",
            "feedback_mode": self.feedback_mode,
            "heuristic_only": self.heuristic_only,
            "classifier_enabled": not self.heuristic_only,
            "fast_live_enabled": self.fast_live_enabled,
            "baseline_gate_enabled": self.baseline_gate_enabled and self.feedback_mode == "heuristic" and not self.heuristic_only,
            "exercise_models": {key: {"status": "ready", "input_version": value.input_version}
                                for key, value in self.exercise_models.items()},
        }
        if exercise_id is not None:
            canonical = analysis_payload({"exercise_id": exercise_id})["exercise_id"]
            model = self.model if canonical == "sit_to_stand" else self.exercise_models.get(canonical)
            ready = model is not None or (self.heuristic_only and self.heuristics is not None and canonical in self.heuristics.exercises)
            result.update(exercise_id=exercise_id, analysis_exercise_id=canonical,
                          status="ready" if ready else "unavailable",
                          model_input_version=getattr(model, "input_version", getattr(model, "model_input_version", None)),
                          error=None if ready else self.exercise_errors.get(canonical, self.error))
        return result

    def assess(
        self,
        summary: dict,
        gold_paths: dict,
        sources: dict,
        *,
        joint_flag_threshold: float = DEFAULT_JOINT_FLAG_THRESHOLD,
        llm: bool = True,
        reference_sessions: list[str] | None = None,
    ) -> None:
        """Attach full-precision assessments using disjoint chronological references."""
        threshold = validate_joint_flag_threshold(joint_flag_threshold)
        rows = load_session_features(gold_paths)
        current = [row for row in rows if row["recording_id"] == summary["recording_id"]]
        arms_checked = bool(current) and self._arms_checked(current[0])
        view = summary.get("camera_view", current[0].get("camera_view") if current else None)
        reference_rows = rows if reference_sessions is None else [
            row for row in rows if sources[row["recording_id"]]["session_id"] in reference_sessions]
        if self.heuristic_only or (self.feedback_mode == "heuristic" and not reference_sessions):
            reference_rows = []
        exercise_id = current[0].get("exercise_id") if current else None
        references = select_references(reference_rows, sources, summary["participant_id"], view, exercise_id)
        by_index = {row["rep_index"]: row for row in current}
        summary["form_analysis"] = {
            **self.settings(exercise_id),
            "reference_reps_used": len(references),
            "joint_flag_threshold": threshold,
            "llm_enabled": llm and self.feedback_mode == "llm",
            "reference_scope": "participant_and_camera_view",
            "reference_arm_status": reference_arm_status(references) if arms_checked else None,
            "baseline_used": len(references) >= REFERENCE_REPS,
        }
        if self.feedback_mode == "heuristic" and (self.heuristic_only or len(references) < REFERENCE_REPS):
            summary["form_analysis"].update(reference_reps_required=0, assessment_basis="heuristic_only" if self.heuristic_only else "heuristic_without_baseline")
        for rep in summary["reps"]:
            row = by_index[rep["rep_index"]]
            assessment = self._assess_rep(
                row, references, sources, threshold=threshold, llm=llm,
                approved_baseline=bool(reference_sessions),
            )
            if row.get("exercise_id"):
                assessment.setdefault("exercise_id", row["exercise_id"])
                assessment.setdefault("exercise", exercise_metadata(row))
            stance = stance_observation(row, references, sources, approved=bool(reference_sessions))
            if stance is not None:
                assessment["stance_width"] = stance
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
        approved_baseline: bool = False,
    ) -> dict:
        if row.get("calibration_status") != "ok" or not row["is_usable"]:
            return {
                "status": "insufficient_data",
                "message": "This rep could not be assessed because camera calibration or movement tracking was unreliable.",
            }
        supported_heuristic = self.heuristics is not None and row.get("exercise_id") in self.heuristics.exercises
        if self.heuristic_only and not supported_heuristic:
            return {"status": "unavailable", "message": "Heuristic-only assessment is not supported for this exercise."}
        if (self.heuristic_only or len(references) < REFERENCE_REPS) and self.feedback_mode == "heuristic" and supported_heuristic:
            # Finalized from raw poses in attach_heuristic_feedback. The trained
            # classifier requires person-relative features and is skipped here.
            return {"status": "assessed", "predicted_correct": False, "probability_correct": None,
                    "needs_review": True, "exercise_id": row["exercise_id"], "baseline_used": False,
                    "assessment_basis": "heuristic_only" if self.heuristic_only else "heuristic_without_baseline",
                    "classifier_status": "disabled_by_config" if self.heuristic_only else "skipped_missing_baseline"}
        if self.model is None and row.get("exercise_id") not in self.exercise_models:
            return {"status": "unavailable", "message": self.error}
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

        if row.get("exercise_id") in self.exercise_recipes:
            model = self.exercise_models.get(row["exercise_id"])
            if model is None:
                return {"status": "unavailable", "message": "The model for this exercise is unavailable."}
            try:
                prediction = model.predict(row, references)
            except (ValueError, TypeError, KeyError):
                return {"status": "insufficient_data", "message": "Required exercise measurements were unavailable."}
            if prediction["incorrect"] is None:
                return {"status": "insufficient_data", "message": "Required exercise measurements were unavailable."}
            return {"status": "assessed", "exercise_id": row["exercise_id"],
                    "predicted_correct": not prediction["incorrect"], "needs_review": prediction["incorrect"],
                    "probability_correct": 1. - prediction["probability"], "baseline_used": True,
                    "reference_reps_used": len(references), "assessment_basis": "exercise_classifier",
                    "model_input_version": model.input_version, "cause": prediction["cause"]}

        # The arm rule's findings are kept as observations only: every rep is scored, and
        # the model itself compares wrist position with the reference reps.
        arms_checked = self._arms_checked(row)
        arm_findings = check_arm_position(row, references) if arms_checked else []
        try:
            personal_gate_enabled = (self.baseline_gate_enabled and approved_baseline
                                     and self.feedback_mode == "heuristic" and isinstance(self.model, FormModel))
            # Runtime personal references replace a stored population gate for
            # this assessment. Keep the saved object and classifier untouched.
            model = replace(self.model, acceptance_gate=None) if personal_gate_enabled else self.model
            predict = (getattr(model, "predict_correctness", model.predict)
                       if self.feedback_mode == "heuristic" else model.predict)
            assessment = predict(row, references, joint_flag_threshold=threshold)
            if assessment.get("status") == "assessed" and personal_gate_enabled:
                gate = assess_personal_baseline(self.model, row, references)
                gate["stored_gate_bypassed"] = self.model.acceptance_gate is not None
                assessment["acceptance_gate"] = gate
                if gate["enabled"] and not gate["passed"]:
                    classifier_correct = assessment.get("classifier_predicted_correct", assessment.get("predicted_correct"))
                    assessment.update(predicted_correct=False, needs_review=True)
                    if classifier_correct:
                        assessment.update(heuristic_review_required=True, heuristic_review_status="pending")
        except (ValueError, TypeError, KeyError):
            return {
                "status": "insufficient_data",
                "message": "Required movement measurements or reference values were unavailable.",
            }
        if arms_checked:
            assessment["arm_findings"] = arm_findings
        if assessment["status"] == "assessed" and llm and self.feedback_mode == "llm":
            assessment["llm_feedback"] = {"status": "pending"}
        return assessment

    def _heuristic_override_checks(self, assessment: dict) -> dict | None:
        """Heuristic checks that may fail a rep the exercise model passed ({name: threshold})."""
        if assessment.get("heuristic_override_checks"):
            return assessment["heuristic_override_checks"]  # repeated snapshot of an already checked rep
        if assessment.get("assessment_basis") != "exercise_classifier" or assessment.get("predicted_correct") is not True:
            return None
        recipe = self.exercise_recipes.get(assessment.get("exercise_id"), {})
        return dict(recipe.get("heuristic_overrides", {})) or None

    @staticmethod
    def _arms_checked(row: dict) -> bool:
        """Arm checks run for sit-to-stand reps that carry arm-position data."""
        return arm_rule_applies(row) and "arm_position_version" in row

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
        for _ in self.iter_feedback(summary):
            pass

    def attach_heuristic_feedback(self, summary: dict, payload: dict, *, baseline=None) -> None:
        """Evaluate completed, segmented reps only; never retain raw poses in the summary."""
        if self.heuristics is not None:
            payload = analysis_payload(payload)
            if "form_analysis" in summary:
                summary["form_analysis"].update(heuristic_baseline=baseline,
                    heuristic_baseline_reps=(baseline or {}).get("rep_count", 0))
                if (baseline or {}).get("rep_count") == 3:
                    summary["form_analysis"]["baseline_used"] = True
            for rep in summary["reps"]:
                if (rep["assessment"].get("height_review_status") == "failed" or
                        (rep["assessment"].get("heuristic_review_required")
                         and rep["assessment"].get("heuristic_review_status") == "complete")):
                    continue  # Preserve resolved verdicts on repeated snapshots.
                assessment = rep["assessment"]
                checks = self._heuristic_override_checks(assessment)
                if checks:
                    result = self.heuristics.evaluate(payload, rep, baseline=baseline, checks=checks)
                    assessment["heuristic_override_checks"] = checks
                    if result.get("selected"):
                        # a clear fault the exercise model missed (e.g. a high raise with a bent elbow)
                        assessment.update(classifier_predicted_correct=True, predicted_correct=False,
                                          form_needs_review=True, needs_review=True,
                                          cause=result["selected"], heuristic_override=result["selected"])
                elif (payload.get("exercise_id") == "side_leg_raise" and assessment.get("status") == "assessed"
                        and assessment.get("predicted_correct") is True):
                    # A classifier pass cannot bypass the requested leg-height
                    # check. Review height alone, preserving the other verdicts.
                    review = {**rep, "assessment": {**assessment, "predicted_correct": False}}
                    height = self.heuristics.evaluate(payload, review, baseline=baseline, checks=("too_low",))
                    if height.get("selected") == "too_low":
                        assessment.update(classifier_predicted_correct=True, predicted_correct=False, needs_review=True,
                                          form_needs_review=True,
                                          height_review_required=True, height_review_status="failed")
                        result = height
                    else:
                        result = self.heuristics.evaluate(payload, rep, baseline=baseline)
                else:
                    result = self.heuristics.evaluate(payload, rep, baseline=baseline)
                # A novelty referral is not a confirmed form error. Resolve it
                # before the frontend decides whether to count this attempt.
                if assessment.get("heuristic_review_required"):
                    assessment["heuristic_review_status"] = "complete" if result["scores"] else "unavailable"
                    if result["scores"]:
                        correct = result.get("selected") is None
                        assessment.update(predicted_correct=correct, form_needs_review=not correct,
                                          needs_review=not correct or bool(assessment.get("pace_needs_review")),
                                          message="Movement checked by the heuristic.")
                    else:
                        assessment.update(predicted_correct=None, needs_review=True,
                                          message="There is not enough tracking data for heuristic review.")
                if assessment.get("assessment_basis") in ("heuristic_without_baseline", "heuristic_only"):
                    assessment["baseline_used"] = (baseline or {}).get("rep_count") == 3
                    if not result["scores"]:
                        assessment.update(status="insufficient_data", predicted_correct=None,
                                          message="This movement could not be checked because the pose tracking was unclear.")
                    else:
                        correct = not any(score > self.heuristics.config.thresholds.get(name, self.heuristics.config.threshold)
                                          for name, score in result["scores"].items())
                        assessment.update(predicted_correct=correct, needs_review=not correct)
                rep["assessment"]["heuristic_feedback"] = result
                rep["assessment"]["accepted_with_accommodation"] = result.get("accepted_with_accommodation", False)

    def iter_feedback(self, summary: dict):
        """Publish each validated/local/error result as it completes, preserving rep order."""
        if self.feedback_mode == "heuristic":
            for index, rep in enumerate(summary["reps"]):
                if "heuristic_feedback" in rep.get("assessment", {}):
                    yield {"rep_index": rep.get("rep_index", index),
                           "feedback": rep["assessment"]["heuristic_feedback"]}
            return
        generator = self.feedback_generator or self.feedback_runtime.generate
        pending = {}
        for index, rep in enumerate(summary["reps"]):
            assessment = rep.get("assessment", {})
            if assessment.get("llm_feedback", {}).get("status") != "pending":
                continue
            future = self.feedback_runtime.submit(
                lambda prediction: self._generate_feedback(prediction, generator), deepcopy(assessment),
            )
            pending[future] = (index, rep)
        for future in as_completed(pending):
            index, rep = pending[future]
            result = future.result()
            rep["assessment"]["llm_feedback"] = result
            yield {"rep_index": rep.get("rep_index", index), "feedback": result}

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

# Existing demo and replay imports remain compatible.
DemoAnalysis = SessionAnalysis
