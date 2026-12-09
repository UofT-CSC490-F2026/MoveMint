"""Demo references come from the first three usable reps in this recording."""
import json
from unittest.mock import Mock

from backend.app.sessions import SessionProcessor
from data_pipeline.tests.frontend_fixtures import session_payload


def test_demo_reserves_three_reps_and_builds_a_personal_profile(data_dirs, monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    processor = SessionProcessor(data_dirs)
    payload = {**session_payload(n_reps=4), "demo_self_baseline": True}
    try:
        status, summary, _ = processor.process(json.dumps(payload), history_sessions=[],
                                              reference_sessions=[payload["session_id"]])
        assert status == 200, summary
        assert len(summary["reps"]) == 4
        assert [rep["assessment"]["status"] for rep in summary["reps"][:3]] == ["calibration_reference"] * 3
        assert summary["reps"][3]["assessment"]["status"] == "assessed"
        assert summary["form_analysis"]["reference_reps_used"] == 3
        assert summary["form_analysis"]["heuristic_baseline_reps"] == 3
    finally:
        processor.close()


def test_live_demo_learns_references_over_incremental_uploads_without_tables(data_dirs, monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    monkeypatch.setenv("FORM_FAST_LIVE_ENABLED", "true")
    processor = SessionProcessor(data_dirs)
    payload = {**session_payload(n_reps=4), "demo_self_baseline": True}
    # Live assessments must use cached movement state rather than rebuild pipeline tables.
    processor.cache.process = Mock(side_effect=AssertionError("Live coaching rebuilt pipeline tables"))
    processor.live_inference._reference_rows = Mock(side_effect=AssertionError("Demo read historical baselines"))
    context = None
    try:
        assert processor.analysis.fast_live_enabled
        for count in range(1, 5):
            start = context["next_start_ms"] if context else 0
            snapshot = {**payload, "frames": [f for f in payload["frames"]
                                              if start <= f["t_ms"] < 4000 + count * 4600]}
            if context:
                snapshot["live_context_token"] = context["context_token"]
                processor.live_inference.validate_context(snapshot, [payload["session_id"]])
            events = list(processor.preview(json.dumps(snapshot), history_sessions=[],
                                            reference_sessions=[payload["session_id"]]))
            summary = events[0]["summary"]
            assert summary["form_analysis"]["reference_reps_used"] == min(count, 3)
            assert summary["reps"][-1]["assessment"]["status"] == (
                "calibration_reference" if count <= 3 else "assessed")
            context = events[-1]["summary"]["coaching_transport"]
            assert context["fast"] is True
        assert summary["form_analysis"]["heuristic_baseline_reps"] == 3
        assert len(snapshot["frames"]) < len(payload["frames"]) / 2
        state = next(iter(processor.live_inference.contexts.values()))
        assert len(state["demo_references"]) == 3
        assert "demo_captures" not in state
        # A retry cannot reserve or count the same attempt again.
        retry = processor.live_inference.preview(snapshot, reference_sessions=[payload["session_id"]])
        assert retry["form_analysis"]["reference_reps_used"] == 3
        assert retry["reps"][-1]["rep_index"] == 3
        assert retry["attempt_status"] == "awaiting_completed_rep"
    finally:
        processor.close()
