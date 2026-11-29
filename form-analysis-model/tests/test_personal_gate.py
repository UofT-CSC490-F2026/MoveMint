"""Approved personal baselines enable runtime referrals without model retraining."""

from copy import deepcopy
from pathlib import Path
import sys
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pytest

from form_analysis.contracts import FORM_FEATURES
from form_analysis.data import FEATURES, SHIFT_FEATURES
from form_analysis.gate_tolerances import DEFAULT_NOISE_FLOORS
from data_pipeline.shared.movement_features import FEATURES as MOVEMENT_FEATURES, SPECS, VERSION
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


def expanded_example():
    model, rep, references = example()
    model.input_features = FORM_FEATURES + MOVEMENT_FEATURES
    model.model_input_version = VERSION
    model.movement_reference = "person_relative"
    for row in [*references, rep]:
        row["knee_asymmetry_max_deg"] = 0.
        row["movement_feature_version"] = VERSION
        for feature, (_, unit, _) in SPECS.items():
            row[feature] = 90. if unit == "deg" else .5 if unit == "fraction" else 2. if unit == "count" else 1.
    return model, rep, references


def test_noise_floors_cover_all_canonical_classifier_inputs_in_correct_units():
    assert set(FEATURES + MOVEMENT_FEATURES + SHIFT_FEATURES) <= set(DEFAULT_NOISE_FLOORS)
    assert DEFAULT_NOISE_FLOORS["knee_rom_pct_of_person_max"] == 10.
    assert DEFAULT_NOISE_FLOORS["knee_rom_ratio_to_baseline"] == .1
    assert DEFAULT_NOISE_FLOORS["knee_velocity_peak_count"] == 1.


@pytest.mark.parametrize("feature", FORM_FEATURES + MOVEMENT_FEATURES)
@pytest.mark.parametrize("direction", [-1., 1.])
def test_each_of_38_inputs_can_independently_trigger_a_range_referral(feature, direction):
    model, rep, references = expanded_example()
    normal = assess_personal_baseline(model, rep, references)
    assert normal["passed"]
    assert normal["checked_features"] == list(model.input_features)
    assert len(normal["features"]) == 38
    raw = {"knee_rom_ratio_to_baseline": "knee_rom_deg", "knee_rom_pct_of_person_max": "knee_rom_deg",
           "trunk_lean_delta_deg": "trunk_lean_max_deg", "knee_asymmetry_delta_deg": "knee_asymmetry_max_deg"}.get(feature, feature)
    rep[raw] = direction * 1e6
    result = assess_personal_baseline(model, rep, references)
    assert result["enabled"]
    assert not result["passed"]
    assert feature in result["out_of_range_features"]


def test_normal_jitter_in_all_movement_measurements_does_not_trigger_gate():
    model, rep, references = expanded_example()
    for feature in MOVEMENT_FEATURES:
        rep[feature] += .25 * DEFAULT_NOISE_FLOORS[feature]
    result = assess_personal_baseline(model, rep, references)
    assert result["passed"]
    assert result["unchecked_features"] == []


def test_missing_optional_features_are_disclosed_and_extremes_in_remaining_features_still_trigger():
    model, rep, references = expanded_example()
    for feature in MOVEMENT_FEATURES:
        if feature != "standing_knee_deg":
            rep[feature] = None
    partial = assess_personal_baseline(model, rep, references)
    assert partial["passed"] and partial["status"] == "partial"
    assert partial["distance_status"] == "skipped_insufficient_coverage"
    assert "left_foot_angle_deg" in partial["unchecked_features"]
    rep["standing_knee_deg"] = 10000.
    extreme = assess_personal_baseline(model, rep, references)
    assert not extreme["passed"]
    assert "standing_knee_deg" in extreme["out_of_range_features"]


def test_insufficient_baseline_observations_are_disclosed_without_a_veto():
    model, rep, references = expanded_example()
    for reference in references[:2]:
        reference["left_foot_angle_deg"] = None
    result = assess_personal_baseline(model, rep, references)
    assert result["passed"]
    assert result["baseline_observation_counts"]["left_foot_angle_deg"] == 1
    assert "left_foot_angle_deg" in result["unchecked_features"]


def test_two_baseline_observations_still_allow_an_extreme_feature_to_be_checked():
    model, rep, references = expanded_example()
    references[0]["left_foot_angle_deg"] = None
    rep["left_foot_angle_deg"] = 1e6
    result = assess_personal_baseline(model, rep, references)
    assert result["baseline_observation_counts"]["left_foot_angle_deg"] == 2
    assert "left_foot_angle_deg" in result["out_of_range_features"]
    assert not result["passed"]


@pytest.mark.parametrize("feature", SHIFT_FEATURES)
def test_v4_shift_features_are_checked_in_the_same_person_relative_space(feature):
    model, rep, references = expanded_example()
    model.input_features = FORM_FEATURES + SHIFT_FEATURES
    assert assess_personal_baseline(model, rep, references)["passed"]
    rep["stance_width_norm" if feature == "stance_width_shift" else "left_wrist_forward_norm"] = 10.
    result = assess_personal_baseline(model, rep, references)
    assert not result["passed"]
    assert feature in result["out_of_range_features"]


def test_runtime_uses_personal_gate_instead_of_stored_legacy_gate_without_mutation():
    model, rep, references = expanded_example()
    legacy_gate = Mock()
    legacy_gate.assess.side_effect = AssertionError("Stored population gate should be bypassed")
    model.acceptance_gate = legacy_gate
    with patch("form_analysis.session_analysis.feedback_settings", return_value={}):
        analysis = SessionAnalysis(model=model, feedback_mode="heuristic")
    sources = {rep["recording_id"]: {"captured_at": "2026-11-28T12:00:00Z"}}
    try:
        assessment = analysis._assess_rep(rep, references, sources, threshold=.5, llm=False, approved_baseline=True)
        assert assessment["predicted_correct"]
        assert assessment["probability_correct"] == .99
        assert assessment["acceptance_gate"]["features"] == list(model.input_features)
        assert assessment["acceptance_gate"]["stored_gate_bypassed"]
        legacy_gate.assess.assert_not_called()
        assert model.acceptance_gate is legacy_gate
    finally:
        analysis.feedback_runtime.close()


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
