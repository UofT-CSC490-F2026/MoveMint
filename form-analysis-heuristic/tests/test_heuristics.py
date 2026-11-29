from copy import deepcopy
import json
from pathlib import Path
import sys
from unittest.mock import Mock, patch

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "form-analysis-heuristic"), str(ROOT / "form-analysis-model")]

from form_heuristics import Config, FeedbackEngine
from form_heuristics.sit_to_stand import measure
from data_pipeline.tests.frontend_fixtures import body, session_payload


def recording():
    def frame(t, bend, lean=0):
        return {"t_ms": t, "n_poses": 1, "world": [list(p) + [.99, .99] for p in body(bend, lean)]}
    return {"participant_id": "person", "session_id": "set", "exercise_id": "sit_to_stand",
            "camera_view": "front", "calibration": {"start_ms": 0, "end_ms": 1000},
            "frames": [frame(i * 100, 0) for i in range(10)] +
                      [frame(1000 + i * 100, 45 if i < 5 or i > 14 else 35) for i in range(20)]}


def rep(index=0, correct=False):
    return {"rep_index": index, "start_ms": 1000, "end_ms": 2900,
            "assessment": {"status": "assessed", "predicted_correct": correct}}


def test_classifier_gate_threshold_and_maximum_selection():
    engine = FeedbackEngine(choose=lambda options: options[0])
    payload = recording()
    assert engine.evaluate(payload, rep(correct=True))["reason"] == "classifier_not_incorrect"
    result = engine.evaluate(payload, rep())
    assert result["selected"] == max(result["scores"], key=result["scores"].get)
    assert result["status"] == "generated"
    assert len(result["summary"]) < 100
    tolerant = FeedbackEngine(Config(threshold=1))
    assert tolerant.evaluate(payload, rep())["selected"] is None
    with pytest.raises(ValueError):
        Config(threshold=float("nan"))


def test_height_translation_and_camera_rotation_invariance():
    payload = recording()
    def scores(p):
        return measure(p["frames"][10:], p["frames"][:10], "front")
    expected = scores(payload)
    changed = deepcopy(payload)
    theta = .6
    rotation = np.array([[1, 0, 0], [0, np.cos(theta), -np.sin(theta)], [0, np.sin(theta), np.cos(theta)]])
    for frame in changed["frames"]:
        for point in frame["world"]:
            point[:3] = list(rotation @ (np.array(point[:3]) * 1.8) + [3, 4, 5])
    assert scores(changed) == expected


def test_individual_limb_proportions_do_not_change_knee_scores():
    original = body(60, 0)
    changed = original.copy()
    for hip, knee, ankle in [(23, 25, 27), (24, 26, 28)]:
        changed[knee] = original[hip] + 1.4 * (original[knee] - original[hip])
        changed[ankle] = changed[knee] + .7 * (original[ankle] - original[knee])
    def frames(points):
        return [{"n_poses": 1, "world": [list(p) + [.99, .99] for p in points]}] * 10
    baseline = frames(body(0, 0))
    a, b = measure(frames(original), baseline, "front"), measure(frames(changed), baseline, "front")
    assert (a["depth"], a["extension"]) == (b["depth"], b["extension"])


def test_low_confidence_missing_calibration_and_side_view():
    p = recording()
    assert "asymmetry" not in measure(p["frames"][10:], p["frames"][:10], "side")
    assert measure(p["frames"][10:], [], "front") is None
    for f in p["frames"][10:]:
        f["world"][25][3] = .1
    assert FeedbackEngine().evaluate(p, rep())["reason"] == "insufficient_tracking"


def test_three_failures_accommodation_expiry_retry_and_isolation():
    engine = FeedbackEngine(Config(accommodation_reps=2))
    engine.register("sit_to_stand", lambda *args: {"depth": .9}, {"depth": ("Please ease back.",)})
    payload = recording()
    for index in range(3):
        result = engine.evaluate(payload, rep(index))
        assert result["selected"] == "depth"
        assert engine.evaluate(payload, rep(index)) is result
    assert result["accommodation_starts_next_rep"] == "depth"
    for index in (3, 4):
        accommodated = engine.evaluate(payload, rep(index))
        assert accommodated["selected"] is None
        assert accommodated["accepted_with_accommodation"]
    assert engine.evaluate(payload, rep(5))["selected"] == "depth"
    assert engine.evaluate({**payload, "participant_id": "other"}, rep(3))["selected"] == "depth"
    assert engine.evaluate({**payload, "session_id": "new"}, rep(3))["selected"] == "depth"


def test_accommodation_does_not_hide_another_problem():
    engine = FeedbackEngine(Config(failed_attempts=1))
    engine.register("sit_to_stand", lambda *args: {"depth": .9, "extension": .6},
                    {"depth": ("Depth cue",), "extension": ("Extension cue",)})
    assert engine.evaluate(recording(), rep())["selected"] == "depth"
    second = engine.evaluate(recording(), rep(1))
    assert second["selected"] == "extension"
    assert not second["accepted_with_accommodation"]


def test_baseline_averages_three_reps_and_personalizes_first_attempt():
    engine = FeedbackEngine()
    baseline_values = iter(({"depth": .6, "extension": .1},
                            {"depth": .9, "extension": .2},
                            {"depth": 1.2, "extension": .3}))
    engine.register("sit_to_stand", lambda *args: next(baseline_values),
                    {"depth": ("Depth cue",), "extension": ("Extension cue",)})
    profile = engine.baseline_profile([(recording(), rep(i)) for i in range(3)])
    assert profile["rep_count"] == 3
    assert profile["scores"] == pytest.approx({"depth": .9, "extension": .2})
    engine.register("sit_to_stand", lambda *args: {"depth": 1., "extension": .25},
                    {"depth": ("Depth cue",), "extension": ("Extension cue",)})
    result = engine.evaluate(recording(), rep(), baseline=profile)
    assert result["scores"] == pytest.approx({"depth": .1, "extension": .05})
    assert result["selected"] is None
    assert not result["accommodated"]
    # Unclipped baseline/current measurements still detect worsening above 1.
    engine.register("sit_to_stand", lambda *args: {"depth": 1.6, "extension": .25},
                    {"depth": ("Depth cue",), "extension": ("Extension cue",)})
    result = engine.evaluate(recording(), rep(1), baseline=profile)
    assert result["scores"]["depth"] == .7
    assert result["selected"] == "depth"
    assert engine.evaluate(recording(), rep(2))["scores"]["depth"] == 1.


def test_incomplete_baselines_do_not_relax_checks():
    engine = FeedbackEngine()
    assert engine.baseline_profile([(recording(), rep())])["rep_count"] == 0
    engine.register("sit_to_stand", lambda *args: None, {})
    assert engine.baseline_profile([(recording(), rep(i)) for i in range(3)])["rep_count"] == 0
    values = iter(({"depth": .8, "heel_lift": .9}, {"depth": .7}, {"depth": .9}))
    engine.register("sit_to_stand", lambda *args: next(values), {})
    profile = engine.baseline_profile([(recording(), rep(i)) for i in range(3)])
    assert profile["scores"] == pytest.approx({"depth": .8})


def test_production_stream_skips_llm_and_attribution(tmp_path, monkeypatch):
    from data_pipeline.frontend import land_payload
    from data_pipeline.shared.config import FrontendConfig
    from backend.app.sessions import SessionProcessor
    from form_analysis.model import FormModel
    from form_analysis.session_analysis import SessionAnalysis

    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    config = FrontendConfig(str(tmp_path / "landing"), str(tmp_path / "silver"), str(tmp_path / "gold"))
    land_payload(json.dumps(session_payload(3, fps=10, session_id="approved")), config.landing_uri)
    estimator = Mock()
    estimator.predict_proba.return_value = np.array([[.99, .01]])
    forbidden = Mock(side_effect=AssertionError("LLM must never run"))
    analysis = SessionAnalysis(model=FormModel("boosted_trees", estimator), feedback_generator=forbidden)
    processor = SessionProcessor(config, analysis=analysis)
    with patch("data_pipeline.tests.frontend_fixtures.SEATED_BEND", 45.):
        payload = session_payload(1, fps=10, session_id="live", captured_at="2026-10-24T14:00:00Z")
    try:
        with patch("form_analysis.model.explain_prediction", side_effect=AssertionError("No attribution")):
            events = list(processor.preview(json.dumps(payload), history_sessions=["approved"], reference_sessions=["approved"]))
        assert [e["type"] for e in events] == ["snapshot", "rep_feedback", "complete"]
        assert events[0]["summary"]["form_analysis"]["llm_enabled"] is False
        feedback = events[1]["feedback"]
        assert feedback["source"] == "heuristic"
        assert feedback["selected"] == "depth"
        forbidden.assert_not_called()
        assert "llm_feedback" not in events[-1]["summary"]["reps"][-1]["assessment"]
    finally:
        processor.close()
