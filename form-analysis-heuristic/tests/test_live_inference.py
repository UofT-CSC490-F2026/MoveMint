from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest.mock import Mock, patch

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "form-analysis-model"), str(ROOT / "form-analysis-heuristic")]

from data_pipeline.frontend import land_payload
from data_pipeline.shared.config import FrontendConfig
from data_pipeline.tests.frontend_fixtures import session_payload
from backend.app.live_inference import ContextExpired
from backend.app.sessions import SessionProcessor
from form_analysis.model import FormModel
from form_analysis.session_analysis import SessionAnalysis
from form_analysis import runtime_config


def test_settings_read_local_file_and_environment_wins(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text("FORM_FEEDBACK_MODE=heuristic\nFORM_FAST_LIVE_ENABLED=true\nFORM_HEURISTIC_THRESHOLD=0.6\n")
    monkeypatch.setattr(runtime_config, "DEFAULT_ENV", path)
    for name in ("FORM_FEEDBACK_MODE", "FORM_FAST_LIVE_ENABLED", "FORM_HEURISTIC_THRESHOLD"):
        monkeypatch.delenv(name, raising=False)
    analysis = SessionAnalysis(model=Mock())
    try:
        assert analysis.feedback_mode == "heuristic"
        assert analysis.fast_live_enabled
        assert analysis.heuristics.config.threshold == .6
    finally:
        analysis.feedback_runtime.close()
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "llm")
    monkeypatch.setenv("FORM_FAST_LIVE_ENABLED", "false")
    analysis = SessionAnalysis(model=Mock())
    assert analysis.feedback_mode == "llm"
    assert not analysis.fast_live_enabled
    analysis.feedback_runtime.close()


def test_heuristic_only_skips_model_loading_and_existing_references(monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    monkeypatch.setenv("FORM_HEURISTIC_ONLY", "true")
    with patch("form_analysis.session_analysis.load_model") as load:
        analysis = SessionAnalysis()
    try:
        load.assert_not_called()
        assert analysis.settings()["status"] == "ready"
        assert analysis.settings()["classifier_enabled"] is False
        result = analysis._assess_rep(
            {"calibration_status": "ok", "is_usable": True, "exercise_id": "sit_to_stand"},
            [{}, {}, {}], {}, threshold=.5, llm=False)
        assert result["assessment_basis"] == "heuristic_only"
        assert result["classifier_status"] == "disabled_by_config"
        assert result["probability_correct"] is None
        assert analysis._assess_rep(
            {"calibration_status": "bad", "is_usable": True}, [], {}, threshold=.5, llm=False
        )["status"] == "insufficient_data"
        for score, correct in ((0.0, True), (1.0, False)):
            analysis.heuristics.evaluate = Mock(return_value={"scores": {"extension": score}})
            rep = {"assessment": dict(result)}
            analysis.attach_heuristic_feedback({"reps": [rep]}, {})
            assert rep["assessment"]["predicted_correct"] is correct
    finally:
        analysis.feedback_runtime.close()


def test_heuristic_only_requires_heuristic_feedback(monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "llm")
    monkeypatch.setenv("FORM_HEURISTIC_ONLY", "true")
    with pytest.raises(ValueError, match="FORM_HEURISTIC_ONLY"):
        SessionAnalysis(model=Mock())


def test_heuristic_only_live_personalizes_from_cached_references_without_classifier(live):
    processor, estimator, payload = live
    processor.analysis.heuristic_only = True
    profile = processor.live_inference.heuristic_baseline(payload, ["approved"])
    assert profile["rep_count"] == 3
    with patch("backend.app.live_inference._recording_rows", side_effect=AssertionError("References were recomputed")):
        events = preview(processor, payload)
    estimator.predict_proba.assert_not_called()
    summary = next(event["summary"] for event in events if event["type"] == "complete")
    assert summary["form_analysis"]["assessment_basis"] == "heuristic_only"
    assert summary["form_analysis"]["baseline_used"] is True
    assert summary["form_analysis"]["heuristic_baseline"] == profile
    assert summary["reps"]
    assert all(rep["assessment"]["classifier_status"] == "disabled_by_config" for rep in summary["reps"])
    assert all(rep["assessment"]["heuristic_feedback"]["baseline_reps_used"] == 3 for rep in summary["reps"])


def test_saved_session_uses_same_personalized_baseline_without_classifier(live):
    processor, estimator, payload = live
    processor.analysis.heuristic_only = True
    profile = processor.live_inference.heuristic_baseline(payload, ["approved"])
    status, summary, _ = processor.process(json.dumps(payload), history_sessions=["approved"],
                                           reference_sessions=["approved"])
    assert status == 200
    assert summary["form_analysis"]["heuristic_baseline"] == profile
    assert summary["form_analysis"]["assessment_basis"] == "heuristic_only"
    assert summary["form_analysis"]["baseline_used"] is True
    assert summary["reps"]
    assert all(rep["assessment"]["heuristic_feedback"]["baseline_reps_used"] == 3 for rep in summary["reps"])
    estimator.predict_proba.assert_not_called()


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    monkeypatch.setenv("FORM_FAST_LIVE_ENABLED", "true")
    monkeypatch.setenv("FORM_HEURISTIC_ONLY", "false")
    estimator = Mock()
    estimator.predict_proba.return_value = np.array([[.99, .01]])
    config = FrontendConfig(str(tmp_path / "landing"), str(tmp_path / "silver"), str(tmp_path / "gold"))
    land_payload(json.dumps(session_payload(3, fps=10, session_id="approved")), config.landing_uri)
    analysis = SessionAnalysis(model=FormModel("boosted_trees", estimator))
    processor = SessionProcessor(config, analysis=analysis)
    payload = session_payload(2, fps=10, session_id="live", captured_at="2026-10-24T14:00:00Z")
    yield processor, estimator, payload
    processor.close()


def preview(processor, payload, references=("approved",)):
    return list(processor.preview(json.dumps(payload), history_sessions=list(references), reference_sessions=list(references)))


def test_fast_path_is_in_memory_incremental_and_retry_safe(live):
    processor, estimator, full = live
    first = {**full, "frames": [f for f in full["frames"] if f["t_ms"] < 7000]}
    with patch("pyarrow.parquet.write_table", side_effect=AssertionError("No tables in live path")), \
         patch("backend.app.sessions.land_payload", side_effect=AssertionError("No landing")), \
         patch("form_analysis.model.explain_prediction", side_effect=AssertionError("No attribution")):
        events = preview(processor, first)
        summary = events[0]["summary"]
        assert summary["form_analysis"]["reference_reps_used"] == 3
        assert len(summary["reps"]) == 1
        assert summary["reps"][0]["assessment"]["status"] == "assessed"
        assert estimator.predict_proba.call_count == 1
        context = summary["coaching_transport"]
        delta = {**full, "live_context_token": context["context_token"],
                 "frames": [f for f in full["frames"] if context["next_start_ms"] <= f["t_ms"] < 11600]}
        assert len(delta["frames"]) < len(first["frames"])
        with patch("backend.app.live_inference.calibrate", side_effect=AssertionError("Calibration must be reused")), \
             patch.object(Path, "read_bytes", side_effect=AssertionError("References must be reused")):
            second = preview(processor, delta)[0]["summary"]
            assert [r["rep_index"] for r in second["reps"]] == [1]
            assert estimator.predict_proba.call_count == 2
            retry = preview(processor, delta)[0]["summary"]
            assert retry["reps"] == second["reps"]
            assert estimator.predict_proba.call_count == 2
    assert not Path(processor.config.silver_uri).exists()
    assert not Path(processor.config.gold_uri).exists()


def test_context_is_scoped_and_reference_reset_invalidates_it(live):
    processor, _, payload = live
    context = preview(processor, payload)[0]["summary"]["coaching_transport"]
    request = {**payload, "live_context_token": context["context_token"]}
    processor.live_inference.validate_context(request, ["approved"])
    for changed, references in [({**request, "participant_id": "other"}, ["approved"]),
                                (request, ["replacement"]), (request, [])]:
        with pytest.raises(ContextExpired):
            processor.live_inference.validate_context(changed, references)
    processor.live_inference.contexts.clear()
    with pytest.raises(ContextExpired):
        processor.live_inference.validate_context(request, ["approved"])


def test_fast_path_does_not_use_unapproved_references(live):
    processor, estimator, payload = live
    summary = preview(processor, payload, references=[])[0]["summary"]
    assert summary["form_analysis"]["reference_reps_used"] == 0
    assert all(r["assessment"]["status"] == "assessed" for r in summary["reps"])
    assert all(r["assessment"]["assessment_basis"] == "heuristic_without_baseline" for r in summary["reps"])
    assert summary["form_analysis"]["reference_reps_required"] == 0
    estimator.predict_proba.assert_not_called()


def test_no_baseline_accepts_clean_reps_and_coaches_shallow_ones(live):
    processor, estimator, full = live
    good = preview(processor, full, references=[])[0]["summary"]
    assert all(r["assessment"]["predicted_correct"] is True for r in good["reps"])
    with patch("data_pipeline.tests.frontend_fixtures.SEATED_BEND", 45.):
        shallow = session_payload(1, fps=10, session_id="shallow", captured_at="2026-10-24T14:00:00Z")
    bad = preview(processor, shallow, references=[])[0]["summary"]["reps"][0]["assessment"]
    assert bad["predicted_correct"] is False
    assert bad["heuristic_feedback"]["selected"] == "depth"
    assert bad["heuristic_feedback"]["status"] == "generated"
    assert bad["probability_correct"] is None
    estimator.predict_proba.assert_not_called()


def test_baseline_free_fallback_does_not_bypass_tracking_quality(live):
    processor, estimator, payload = live
    analysis = processor.analysis
    row = {"exercise_id": "sit_to_stand", "calibration_status": "low_visibility", "is_usable": True}
    result = analysis._assess_rep(row, [], {}, threshold=.5, llm=False)
    assert result["status"] == "insufficient_data"
    estimator.predict_proba.assert_not_called()


def test_saved_recording_also_uses_baseline_free_fallback(live):
    processor, estimator, payload = live
    status, summary, _ = processor.process(json.dumps(payload), history_sessions=[], reference_sessions=[])
    assert status == 200
    assert summary["form_analysis"]["baseline_used"] is False
    assert all(r["assessment"]["assessment_basis"] == "heuristic_without_baseline" for r in summary["reps"])
    assert all(r["assessment"]["predicted_correct"] is True for r in summary["reps"])
    estimator.predict_proba.assert_not_called()


def test_patient_recording_can_supply_three_usable_references(live):
    from backend.app.reference_capture import reference_check

    processor, estimator, payload = live
    recording = session_payload(3, fps=10, session_id="patient-reference")
    status, summary, _ = processor.process(json.dumps(recording), history_sessions=[], reference_sessions=[])
    assert status == 200
    assert reference_check(summary) == {"usableReps": 3, "needed": 3, "ok": True}
    coached = preview(processor, payload, references=["patient-reference"])[0]["summary"]
    assert coached["form_analysis"]["reference_reps_used"] == 3
    assert coached["form_analysis"]["baseline_used"] is True
    assert all(r["assessment"]["status"] == "assessed" for r in coached["reps"])
    assert estimator.predict_proba.call_count == 2
