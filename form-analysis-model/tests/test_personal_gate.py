"""Approved personal baselines enable runtime referrals without model retraining."""

from copy import deepcopy
from pathlib import Path
import sys
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pytest

from form_analysis.contracts import FORM_FEATURES
from form_analysis.model import FormModel
from form_analysis.personal_gate import assess_personal_baseline
from form_analysis.session_analysis import SessionAnalysis
from test_form_analysis import synthetic_rows


def example():
    rows = synthetic_rows().iloc[:11].to_dict("records")
    for row in rows:
        row.update(calibration_status="ok", camera_view="front", start_ms=row["rep_index"] * 2500)
    references = [rows[i] for i in (0, 2, 4)]
    candidate = rows[6]
    estimator = Mock()
    estimator.predict_proba.return_value = np.array([[.01, .99]])
    # An unsupported tree explanation avoids requiring a fitted explainer in
    # this fixture; the shared prediction and gate paths still run normally.
    model = FormModel("boosted_trees", estimator, input_features=FORM_FEATURES)
    return model, candidate, references


def test_personal_gate_accepts_small_jitter_and_refers_extreme_motion_without_mutating_model():
    model, rep, references = example()
    before = deepcopy(references)
    rep["trunk_lean_max_deg"] += 2
    normal = assess_personal_baseline(model, rep, references)
    assert normal["enabled"] and normal["passed"]
    assert normal["source"] == "personal_baseline"
    assert normal["reference_reps"] == 3
    rep["trunk_lean_max_deg"] = 120
    extreme = assess_personal_baseline(model, rep, references)
    assert not extreme["passed"]
    assert "trunk_lean_delta_deg" in extreme["out_of_range_features"]
    assert references == before
    assert model.acceptance_gate is None


@pytest.mark.parametrize("change", ["missing", "person", "view", "unusable", "duplicate"])
def test_invalid_baselines_cannot_enable_gate(change):
    model, rep, references = example()
    if change == "missing":
        references.pop()
    elif change == "person":
        references[0]["participant_id"] = "other"
    elif change == "view":
        references[0]["camera_view"] = "side"
    elif change == "unusable":
        references[0]["is_usable"] = False
    else:
        references[1] = references[0]
        with pytest.raises(ValueError, match="distinct"):
            assess_personal_baseline(model, rep, references)
        return
    assert assess_personal_baseline(model, rep, references)["enabled"] is False


@pytest.mark.parametrize("approved,enabled,mode,expected", [
    (True, True, "heuristic", True), (False, True, "heuristic", False),
    (True, False, "heuristic", False), (True, True, "llm", False)])
def test_runtime_gate_requires_approved_baseline_and_heuristic_mode(approved, enabled, mode, expected):
    model, rep, references = example()
    rep["trunk_lean_max_deg"] = 120
    settings = {"FORM_BASELINE_GATE_ENABLED": str(enabled).lower()}
    with patch("form_analysis.session_analysis.feedback_settings", return_value=settings):
        analysis = SessionAnalysis(model=model, feedback_mode=mode)
    sources = {rep["recording_id"]: {"captured_at": "2026-11-28T12:00:00Z"}}
    try:
        assessment = analysis._assess_rep(rep, references, sources, threshold=.5, llm=False,
                                          approved_baseline=approved)
        assert assessment["acceptance_gate"]["enabled"] is expected
        assert assessment["probability_correct"] == .99
        assert assessment["predicted_correct"] is (not expected)
        if expected:
            assert assessment["heuristic_review_status"] == "pending"
            analysis.heuristics = Mock()
            analysis.heuristics.evaluate.return_value = {"scores": {"trunk_lean": .1}, "selected": None}
            summary = {"reps": [{"assessment": assessment}]}
            analysis.attach_heuristic_feedback(summary, {})
            assert assessment["predicted_correct"] is True
            assert assessment["heuristic_review_status"] == "complete"
    finally:
        analysis.feedback_runtime.close()
