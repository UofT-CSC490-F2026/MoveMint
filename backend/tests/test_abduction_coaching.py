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


def test_classifier_pass_cannot_count_repeated_low_leg_raises_live_or_saved(tmp_path, monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    monkeypatch.setenv("FORM_FAST_LIVE_ENABLED", "true")
    monkeypatch.setenv("FORM_HEURISTIC_ONLY", "false")
    config = FrontendConfig(*(str(tmp_path / name) for name in ("landing", "silver", "gold")))
    analysis = SessionAnalysis(feedback_mode="heuristic")
    processor = SessionProcessor(config, analysis=analysis)
    try:
        reference = abduction_payload("side_leg_raise", session="height-reference")
        status, _, _ = processor.process(json.dumps(reference), history_sessions=[], reference_sessions=[])
        assert status == 200
        monkeypatch.setattr(analysis.exercise_models["side_leg_raise"], "predict",
                            lambda *args: {"incorrect": False, "probability": .01, "cause": None})
        current = abduction_payload("side_leg_raise", peak=25, reps=5, session="low-home")
        current["captured_at"] = "2026-11-29T13:00:00Z"
        live = list(processor.preview(json.dumps(current), history_sessions=[], reference_sessions=["height-reference"]))[-1]["summary"]
        status, saved, _ = processor.process(json.dumps(current), history_sessions=["height-reference"], reference_sessions=["height-reference"])
        assert status == 200, saved
        for summary in (live, saved):
            assert len(summary["reps"]) == 5
            for rep in summary["reps"]:
                a = rep["assessment"]
                assert a["classifier_predicted_correct"] is True
                assert a["predicted_correct"] is False
                assert a["heuristic_feedback"]["selected"] == "too_low"
                assert a["accepted_with_accommodation"] is False
    finally:
        processor.close()


@pytest.mark.parametrize("peak,issue,bad", [(8, "too_low", False), (25, "too_low", False), (45, None, False), (35, "knee_bent", True)])
def test_side_leg_live_and_saved_assess_range_and_form(tmp_path, monkeypatch, peak, issue, bad):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    monkeypatch.setenv("FORM_FAST_LIVE_ENABLED", "true")
    monkeypatch.setenv("FORM_HEURISTIC_ONLY", "true")
    config = FrontendConfig(*(str(tmp_path / name) for name in ("landing", "silver", "gold")))
    processor = SessionProcessor(config, analysis=SessionAnalysis(feedback_mode="heuristic"))
    try:
        payload = abduction_payload("side_leg_raise", peak=peak, bad=bad, reps=1)
        payload["camera_view"] = "front"
        live = list(processor.preview(json.dumps(payload), history_sessions=[], reference_sessions=[]))[-1]["summary"]
        status, saved, _ = processor.process(json.dumps(payload), history_sessions=[], reference_sessions=[])
        assert status == 200, saved
        for summary in (live, saved):
            assert len(summary["reps"]) == 1
            assessment = summary["reps"][0]["assessment"]
            assert assessment["status"] == "assessed", assessment
            assert assessment["heuristic_feedback"]["selected"] == issue
            assert assessment["predicted_correct"] is (issue is None)
    finally:
        processor.close()


@pytest.mark.parametrize("exercise", ["arm_abduction", "side_leg_raise"])
def test_consecutive_abduction_reps_survive_incremental_uploads_and_retries(tmp_path, monkeypatch, exercise):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    monkeypatch.setenv("FORM_FAST_LIVE_ENABLED", "true")
    monkeypatch.setenv("FORM_HEURISTIC_ONLY", "true")
    config = FrontendConfig(*(str(tmp_path / name) for name in ("landing", "silver", "gold")))
    processor = SessionProcessor(config, analysis=SessionAnalysis(feedback_mode="heuristic"))
    try:
        payload = abduction_payload(exercise, rest_frames=0)
        last = payload["frames"][-1]
        payload["frames"] += [{**last, "t_ms": last["t_ms"] + i * 50} for i in range(1, 6)]
        cursor = None
        for index, end in enumerate((5150, 7200, 9350)):
            request = {**payload, "frames": [f for f in payload["frames"] if f["t_ms"] <= end]}
            if cursor:
                request.update(live_context_token=cursor["context_token"], calibration=None,
                               frames=[f for f in request["frames"] if f["t_ms"] >= cursor["next_start_ms"]])
            summary = list(processor.preview(json.dumps(request), history_sessions=[], reference_sessions=[]))[-1]["summary"]
            assert [r["rep_index"] for r in summary["reps"]] == [index]
            assert summary["reps"][0]["assessment"]["predicted_correct"] is True
            retry = list(processor.preview(json.dumps(request), history_sessions=[], reference_sessions=[]))[-1]["summary"]
            assert retry["reps"] == summary["reps"]
            cursor = summary["coaching_transport"]
        status, saved, _ = processor.process(json.dumps(payload), history_sessions=[], reference_sessions=[])
        assert status == 200, saved
        assert [r["rep_index"] for r in saved["reps"]] == [0, 1, 2]
    finally:
        processor.close()


def test_incremental_upload_does_not_reinterpret_return_jitter_as_an_extra_rep(tmp_path, monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    monkeypatch.setenv("FORM_FAST_LIVE_ENABLED", "true")
    monkeypatch.setenv("FORM_HEURISTIC_ONLY", "true")
    config = FrontendConfig(*(str(tmp_path / name) for name in ("landing", "silver", "gold")))
    processor = SessionProcessor(config, analysis=SessionAnalysis(feedback_mode="heuristic"))
    try:
        # The return briefly overshoots zero before settling at 5 degrees. A
        # fresh detector at the upload cursor mistakes a later 15-degree wobble
        # for a 12-degree lift; the ongoing recording correctly sees only 10.
        first = [0] * 68 + [0, 20, 40, 60, 80, 90, 80, 60, 40, 20, 0, 0, 5, 5, 5] + [5] * 10
        angles = first + [5, 10] + [15] * 8 + [10, 5] + [5] * 10 + [5, 20, 40, 50, 50, 40, 20, 5] + [5] * 10
        poses = {a: abduction_payload("arm_abduction", reps=1, peak=a)["frames"][94] for a in set(angles)}
        payload = {**abduction_payload("arm_abduction", reps=1),
                   "frames": [{**poses[a], "t_ms": i * 50} for i, a in enumerate(angles)]}
        initial = {**payload, "frames": payload["frames"][:len(first)]}
        result = list(processor.preview(json.dumps(initial), history_sessions=[], reference_sessions=[]))[-1]["summary"]
        assert len(result["reps"]) == 1
        cursor = result["coaching_transport"]
        incremental = {**payload, "calibration": None, "live_context_token": cursor["context_token"],
                       "frames": [f for f in payload["frames"] if f["t_ms"] >= cursor["next_start_ms"]]}
        new = list(processor.preview(json.dumps(incremental), history_sessions=[], reference_sessions=[]))[-1]["summary"]
        assert [r["rep_index"] for r in new["reps"]] == [1]
        status, saved, _ = processor.process(json.dumps(payload), history_sessions=[], reference_sessions=[])
        assert status == 200, saved
        assert len(saved["reps"]) == 2
        assert [(r["start_ms"], r["end_ms"]) for r in result["reps"] + new["reps"]] == [
            (r["start_ms"], r["end_ms"]) for r in saved["reps"]]
    finally:
        processor.close()
