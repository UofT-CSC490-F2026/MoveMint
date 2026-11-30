"""Exercise IDs, full processing, reference selection and live NDJSON agree."""
import json
from pathlib import Path
import sys

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "form-analysis-model")]

from backend.app.sessions import SessionProcessor
from data_pipeline.shared.config import FrontendConfig
from data_pipeline.tests.abduction_fixtures import abduction_payload
from form_analysis.session_analysis import SessionAnalysis


@pytest.mark.parametrize("exercise,canonical", [("arm_abduction", "shoulder_abduction"), ("side_leg_raise", "side_leg_raise")])
def test_live_and_saved_use_the_exercise_model_and_approved_references(tmp_path, monkeypatch, exercise, canonical):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    monkeypatch.setenv("FORM_FAST_LIVE_ENABLED", "true")
    monkeypatch.setenv("FORM_HEURISTIC_ONLY", "false")
    config = FrontendConfig(*(str(tmp_path / name) for name in ("landing", "silver", "gold")))
    analysis = SessionAnalysis(feedback_mode="heuristic")
    processor = SessionProcessor(config, analysis=analysis)
    try:
        reference = abduction_payload(exercise, session="reference")
        status, summary, returned = processor.process(json.dumps(reference), history_sessions=[], reference_sessions=[])
        assert status == 200, summary
        assert returned["exercise_id"] == exercise  # stable application/DB identity
        assert len(summary["reps"]) == 3
        current = abduction_payload(exercise, session="home", bad=exercise == "arm_abduction")
        current["captured_at"] = "2026-11-29T13:00:00Z"
        events = list(processor.preview(json.dumps(current), history_sessions=[], reference_sessions=["reference"]))
        assert [e["type"] for e in events] == ["snapshot", "rep_feedback", "complete"]
        live = events[-1]["summary"]
        assert len(live["reps"]) == 3
        assert live["form_analysis"]["reference_reps_used"] == 3
        assert live["form_analysis"]["analysis_exercise_id"] == canonical
        assert all(r["assessment"]["assessment_basis"] == "exercise_classifier" for r in live["reps"])
        assert all(r["exercise_id"] == canonical for r in live["reps"])
        assert all("heuristic_feedback" in r["assessment"] for r in live["reps"])
        if exercise == "arm_abduction":
            assert any(r["assessment"]["predicted_correct"] is False for r in live["reps"])
            assert any(r["assessment"]["heuristic_feedback"]["selected"] == "elbow_bent" for r in live["reps"])
        # Incremental snapshots and retries retain the canonical context and rep IDs.
        cursor = live["coaching_transport"]
        incremental = {**current, "live_context_token": cursor["context_token"], "calibration": None,
                       "frames": [f for f in current["frames"] if f["t_ms"] >= cursor["next_start_ms"]]}
        processor.live_inference.validate_context(incremental, ["reference"])
        retry = list(processor.preview(json.dumps(incremental), history_sessions=[], reference_sessions=["reference"]))[-1]["summary"]
        assert retry["reps"][-1]["rep_index"] == 2
        status, saved, _ = processor.process(json.dumps(current), history_sessions=["reference"], reference_sessions=["reference"])
        assert status == 200, saved
        assert len(saved["reps"]) == len(live["reps"])
        for a, b in zip(live["reps"], saved["reps"]):
            assert b["assessment"]["probability_correct"] == pytest.approx(a["assessment"]["probability_correct"], abs=1e-5)
    finally:
        processor.close()


def test_model_registry_can_be_mounted_and_paths_overridden(tmp_path):
    from form_analysis.exercise_registry import model_paths
    registry = tmp_path / "models.json"
    registry.write_text(json.dumps({"shoulder_abduction": "weights/arm.joblib"}))
    assert model_paths({"FORM_EXERCISE_MODEL_REGISTRY": str(registry)}) == {"shoulder_abduction": tmp_path / "weights/arm.joblib"}
    assert model_paths({"FORM_EXERCISE_MODEL_REGISTRY": str(registry), "SHOULDER_ABDUCTION_MODEL_PATH": "/mounted/model.joblib"})["shoulder_abduction"] == Path("/mounted/model.joblib")


@pytest.mark.parametrize("exercise", ["arm_abduction", "side_leg_raise"])
def test_backend_detects_only_the_requested_side(exercise):
    from data_pipeline.adapters.frontend import clean_frames, analysis_payload
    from data_pipeline.shared.abduction_live import segment_exercise
    payload = abduction_payload(exercise, side="left")
    frames, _ = clean_frames("recording", payload["frames"])
    standing = [f for f in frames if f["timestamp_ms"] < 3000]
    movement = [f for f in frames if f["timestamp_ms"] >= 3000]
    canonical = analysis_payload(payload)["exercise_id"]
    assert len(segment_exercise(movement, canonical, side="left", calibration_frames=standing)) == 3
    assert segment_exercise(movement, canonical, side="right", calibration_frames=standing) == []
