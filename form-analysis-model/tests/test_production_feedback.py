"""The production session processor shares inference and caching, not demo HTTP routes."""

from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest.mock import Mock, patch

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from data_pipeline.adapters.frontend import recording_id_for
from data_pipeline.frontend import land_payload, run_gold, run_silver
from form_analysis.session_data import load_session_features
from data_pipeline.shared.config import FrontendConfig
from data_pipeline.tests.frontend_fixtures import session_payload
from backend.app.sessions import SessionProcessor
from form_analysis.model import FormModel
from form_analysis.session_analysis import SessionAnalysis


def test_live_shallow_feedback_uses_approved_references_and_cleans_up_snapshots(tmp_path):
    config = FrontendConfig(str(tmp_path / "landing"), str(tmp_path / "silver"), str(tmp_path / "gold"))
    baseline = session_payload(3, fps=10, session_id="approved")
    land_payload(json.dumps(baseline), config.landing_uri)
    land_payload(json.dumps(session_payload(3, fps=10, session_id="rejected")), config.landing_uri)
    with patch("data_pipeline.tests.frontend_fixtures.SEATED_BEND", 45.):
        shallow = session_payload(2, fps=10, session_id="live", captured_at="2026-10-24T14:00:00Z")
    estimator = Mock()
    estimator.predict_proba.return_value = np.array([[.01, .99]])
    generated = []
    def feedback(prediction):
        generated.append(deepcopy(prediction))
        return {"status": "generated", "summary": "Try lowering back toward the chair comfortably."}
    analysis = SessionAnalysis(model=FormModel("boosted_trees", estimator), feedback_generator=feedback)
    processor = SessionProcessor(config, analysis=analysis)
    try:
        stream = processor.preview(json.dumps(shallow), history_sessions=["approved"], reference_sessions=["approved"])
        first = next(stream)
        assert first["type"] == "snapshot"
        assert not generated  # local assessment is delivered before any network feedback work
        summary = first["summary"]
        assert summary["sessions_in_run"] == 2  # rejected clinic recording is absent
        assert summary["form_analysis"]["reference_reps_used"] == 3
        assert summary["form_analysis"]["reference_arm_status"] == "ok"
        assert "arm_position" in summary["reps"][0]
        assert "paths" not in summary
        assert summary["reps"][-1]["assessment"]["movement_findings"][0]["issue"] == "shallower_knee_bend"
        rest = list(stream)
        assert [event["type"] for event in rest] == ["rep_feedback", "complete"]
        assert len(generated) == 1  # don't regenerate cues for earlier reps in a cumulative snapshot
        assert not (Path(config.landing_uri) / baseline["participant_id"] / "live.json").exists()
        entries = list(processor.cache.root.glob("*/entry.json"))
        assert len(entries) == 1  # only durable history, no growing snapshot cache
        second = list(processor.preview(json.dumps(shallow), history_sessions=["approved"], reference_sessions=["approved"]))
        assert second[0]["summary"]["processing_cache"]["hits"] == 1
        assert len(list(processor.cache.root.glob("*/entry.json"))) == 1
    finally:
        analysis.feedback_runtime.close()


def test_approved_references_do_not_fall_back_to_an_unapproved_earlier_recording(tmp_path):
    config = FrontendConfig(str(tmp_path / "landing"), str(tmp_path / "silver"), str(tmp_path / "gold"))
    land_payload(json.dumps(session_payload(3, fps=10, session_id="home")), config.landing_uri)
    estimator = Mock()
    analysis = SessionAnalysis(model=FormModel("boosted_trees", estimator))
    processor = SessionProcessor(config, analysis=analysis)
    try:
        payload = session_payload(1, fps=10, session_id="live", captured_at="2026-10-24T14:00:00Z")
        events = list(processor.preview(json.dumps(payload), history_sessions=["home"], reference_sessions=["missing-approved"]))
        assert events[0]["summary"]["form_analysis"]["reference_reps_used"] == 0
        assert events[0]["summary"]["reps"][0]["assessment"]["status"] == "awaiting_reference"
        estimator.predict_proba.assert_not_called()
    finally:
        analysis.feedback_runtime.close()


@pytest.mark.parametrize("feedback_mode", ["llm", "heuristic"])
def test_stance_width_flags_a_passing_rep_without_changing_its_verdict(tmp_path, feedback_mode):
    baseline = session_payload(3, fps=10, session_id="approved")
    landing = str(tmp_path / "landing")
    approved = land_payload(json.dumps(baseline), landing)
    payload = session_payload(2, fps=10, session_id="live", captured_at="2026-10-24T14:00:00Z")
    for frame in payload["frames"]:
        outward = 0.07 if frame["world"][27][0] < frame["world"][28][0] else -0.07
        for joint in (27, 29, 31):
            frame["world"][joint][0] -= outward
        for joint in (28, 30, 32):
            frame["world"][joint][0] += outward
    estimator = Mock()
    estimator.predict_proba.return_value = np.array([[.01, .99]])
    analysis = SessionAnalysis(model=FormModel("boosted_trees", estimator), feedback_mode=feedback_mode,
                               feedback_generator=lambda _: {"status": "local"})
    current = land_payload(json.dumps(payload), landing)
    silver, _ = run_silver([approved, current], str(tmp_path / "silver"))
    gold = run_gold(silver, str(tmp_path / "gold"))
    rows = load_session_features(gold)
    current_id = recording_id_for(payload)
    approved_id = recording_id_for(baseline)
    sources = {current_id: payload, approved_id: baseline}
    current_rows = [row for row in rows if row["recording_id"] == current_id]
    summary = {"recording_id": current_id, "participant_id": current_rows[0]["participant_id"], "camera_view": "front",
               "reps": [{"rep_index": row["rep_index"]} for row in current_rows]}
    try:
        analysis.assess(summary, gold, sources, reference_sessions=["approved"])
        assessment = summary["reps"][-1]["assessment"]
        assert assessment.get("predicted_correct"), (assessment, summary["form_analysis"])
        assert not assessment["needs_review"]
        assert assessment["stance_width"]["direction"] == "wider"
        assert assessment["stance_width"]["unit"] == "hip_widths"
        analysis.assess(summary, gold, sources)
        assert summary["reps"][-1]["assessment"]["stance_width"] == {
            "status": "unavailable", "reason": "no_approved_reference",
        }
    finally:
        analysis.feedback_runtime.close()
