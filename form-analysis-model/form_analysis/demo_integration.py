"""Assess demo gold reps with disjoint movement references and optional GPT text."""

from datetime import datetime
import math
from pathlib import Path

import joblib
import pyarrow.parquet as pq

from .joint_flags import DEFAULT_JOINT_FLAG_THRESHOLD, validate_joint_flag_threshold
from .model import FormModel


DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[1] / "artifacts/initial/model.joblib"
REFERENCE_REPS = 3


def reference_eligible(row: dict) -> bool:
    """Camera calibration and movement quality must both support a reference."""
    return (row.get("is_usable") is True and row.get("calibration_status") == "ok"
            and all(row.get(name) is not None and math.isfinite(row[name])
                    for name in ("knee_rom_deg", "rep_duration_ms", "trunk_lean_max_deg", "knee_peak_velocity_norm"))
            and row["knee_rom_deg"] >= 1 and row["rep_duration_ms"] > 0)


class DemoAnalysis:
    """Load the candidate once; never send landmarks or credentials to the browser."""

    def __init__(self, model_path: Path = DEFAULT_MODEL_PATH, *, model=None, feedback_generator=None):
        self.model = model
        self.error = None
        self.feedback_generator = feedback_generator
        if self.model is None:
            try:
                candidate = joblib.load(model_path)
                if not isinstance(candidate, FormModel) or candidate.feature_set_version != "fs_v1":
                    raise ValueError("unsupported model artifact")
                self.model = candidate
            except Exception:
                self.error = "Form model unavailable. Train a candidate or start the backend with --form-model pointing to its model.joblib."

    def settings(self) -> dict:
        return {"status": "ready" if self.model is not None else "unavailable",
                "error": self.error, "reference_reps_required": REFERENCE_REPS,
                "joint_flag_threshold": DEFAULT_JOINT_FLAG_THRESHOLD, "llm_enabled": True}

    def assess(self, summary: dict, gold_paths: dict, sources: dict, *,
               joint_flag_threshold: float = DEFAULT_JOINT_FLAG_THRESHOLD, llm: bool = True) -> None:
        """Attach assessments using full-precision features from the participant's history.

        Camera view is part of reference identity. Order by capture time and rep
        start, not filenames, and reserve reference reps from scoring forever.
        """
        threshold = validate_joint_flag_threshold(joint_flag_threshold)
        rows = pq.read_table(gold_paths["session_rep_features"]).to_pylist()
        current = [row for row in rows if row["recording_id"] == summary["recording_id"]]
        view = summary.get("camera_view", current[0].get("camera_view") if current else None)
        candidates = [row for row in rows if row["participant_id"] == summary["participant_id"]
                      and row.get("camera_view") == view and reference_eligible(row)]
        def order(row):
            return (datetime.fromisoformat(sources[row["recording_id"]]["captured_at"]).timestamp(),
                    row["start_ms"], row["recording_id"], row["rep_index"])

        references = sorted(candidates, key=order)[:REFERENCE_REPS]
        reference_keys = {(row["recording_id"], row["rep_index"]) for row in references}
        by_index = {row["rep_index"]: row for row in current}
        summary["form_analysis"] = {**self.settings(), "reference_reps_used": len(references),
                                    "joint_flag_threshold": threshold, "llm_enabled": llm,
                                    "reference_scope": "participant_and_camera_view"}
        for rep in summary["reps"]:
            row = by_index[rep["rep_index"]]
            if self.model is None:
                assessment = {"status": "unavailable", "message": self.error}
            elif row.get("calibration_status") != "ok" or not row["is_usable"]:
                assessment = {"status": "insufficient_data", "message": "This rep could not be assessed because camera calibration or movement tracking was unreliable."}
            elif (row["recording_id"], row["rep_index"]) in reference_keys:
                assessment = {"status": "calibration_reference", "message": "This movement rep is reserved as a reference and is not scored."}
            elif len(references) < REFERENCE_REPS:
                assessment = {"status": "awaiting_reference", "message": "Three usable movement reference reps are needed before assessment."}
            elif order(row) <= order(references[-1]):
                assessment = {"status": "insufficient_data", "message": "This rep preceded completion of the movement reference set."}
            else:
                try:
                    assessment = self.model.predict(row, references, joint_flag_threshold=threshold)
                except (ValueError, TypeError, KeyError):
                    assessment = {"status": "insufficient_data", "message": "Required movement measurements or reference values were unavailable."}
                if assessment["status"] == "assessed" and llm:
                    assessment["llm_feedback"] = {"status": "pending"}
            rep["assessment"] = assessment

    def complete_feedback(self, summary: dict) -> None:
        """Generate only pending feedback. Completed results are cached in the summary."""
        from .llm_feedback import FeedbackError

        if self.feedback_generator is None:
            from .llm_feedback import generate_feedback
            generator = generate_feedback
        else:
            generator = self.feedback_generator
        for rep in summary["reps"]:
            assessment = rep.get("assessment", {})
            if assessment.get("llm_feedback", {}).get("status") != "pending":
                continue
            try:
                assessment["llm_feedback"] = generator(assessment)
            except ImportError:
                assessment["llm_feedback"] = {"status": "error", "message": "AI feedback dependencies are missing. Install form-analysis-model/requirements-llm.txt on the backend."}
            except FeedbackError as error:
                assessment["llm_feedback"] = {"status": "error", "message": str(error)}
            except Exception:
                assessment["llm_feedback"] = {"status": "error", "message": "AI feedback could not be generated. The movement assessment is still available."}
