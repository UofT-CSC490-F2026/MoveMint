from math import cos, sin, radians
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "form-analysis-heuristic")]

from form_heuristics import Config, FeedbackEngine
from form_heuristics.side_leg_raise import RESPONSES, Tolerances, measure
from form_heuristics.sit_to_stand import dot, unit


def rotate(v, axis, degrees):
    axis = unit(axis)
    cross = (axis[1] * v[2] - axis[2] * v[1], axis[2] * v[0] - axis[0] * v[2], axis[0] * v[1] - axis[1] * v[0])
    c, s = cos(radians(degrees)), sin(radians(degrees))
    return [v[i] * c + cross[i] * s + axis[i] * dot(axis, v) * (1 - c) for i in range(3)]


def frame(t=0, elevation=0, *, side="right", knee_bend=0, forward=0, hike=0, lean=0):
    p = {11: [-.18, -.5, 0], 12: [.18, -.5, 0], 23: [-.1, 0, 0], 24: [.1, 0, 0]}
    for s, hip, knee, ankle, sign in (("left", 23, 25, 27, -1), ("right", 24, 26, 28, 1)):
        e, f, b = (elevation, forward, knee_bend) if side == s else (0, 0, 0)
        thigh = [sign * sin(radians(e)) * cos(radians(f)), cos(radians(e)), sin(radians(e)) * sin(radians(f))]
        shank = rotate(thigh, [thigh[1], -thigh[0], 0], b)
        if side == s:
            p[hip][1] -= hike
        p[knee] = [p[hip][i] + .4 * thigh[i] for i in range(3)]
        p[ankle] = [p[knee][i] + .4 * shank[i] for i in range(3)]
    if lean:
        for j in (11, 12):
            p[j] = rotate(p[j], [0, 0, 1], lean)
    world = [[0, 0, 0, .99, .99] for _ in range(33)]
    for j, point in p.items():
        world[j] = point + [.99, .99]
    return {"t_ms": t, "n_poses": 1, "world": world}


def standing():
    return [frame(t=i * 100) for i in range(10)]


def cycle(peak=40, *, side="right", **faults):
    frames = []
    for i in range(41):
        w = sin(i * 3.141592653589793 / 40)
        frames.append(frame(t=1000 + i * 100, elevation=peak * w, side=side,
                            **{key: value * w for key, value in faults.items()}))
    return frames


def payload(frames=None, view="oblique"):
    return {"participant_id": "person", "session_id": "leg-set", "exercise_id": "side_leg_raise",
            "camera_view": view, "calibration": {"start_ms": 0, "end_ms": 1000},
            "frames": standing() + (cycle() if frames is None else frames)}


def rep(index=0, correct=False):
    return {"rep_index": index, "start_ms": 1000, "end_ms": 5000,
            "assessment": {"status": "assessed", "predicted_correct": correct}}


@pytest.mark.parametrize("side", ["left", "right"])
def test_healthy_raise_and_each_fault_on_both_sides(side):
    good = measure(cycle(side=side), standing(), "oblique")
    assert set(good) == set(RESPONSES)
    assert all(score == 0 for score in good.values())
    cases = (("too_low", {"peak": 8}), ("knee_bent", {"knee_bend": 40}),
             ("leg_forward", {"forward": 50}), ("knee_back", {"forward": -50}), ("hip_hike", {"hike": .08}),
             ("trunk_lean", {"lean": 20}))
    for issue, kwargs in cases:
        scores = measure(cycle(side=side, **kwargs), standing(), "oblique")
        assert scores[issue] > .35, (issue, scores)
        assert 0 <= scores[issue] <= 1


def test_view_reliability_and_turning_away_omit_checks():
    assert set(measure(cycle(), standing(), "front")) == {"too_low", "knee_bent", "hip_hike", "trunk_lean"}
    assert set(measure(cycle(), standing(), "side")) == {"knee_bent", "leg_forward", "knee_back"}
    assert set(measure(cycle(), standing())) == {"knee_bent"}
    frames = cycle()
    for f in frames:
        for p in f["world"]:
            p[:3] = rotate(p[:3], [0, 1, 0], 60)
    assert set(measure(frames, standing(), "oblique")) == {"knee_bent"}


def test_camera_rotation_scale_and_translation_preserve_scores():
    frames, calibration = cycle(knee_bend=30, lean=15, hike=.05), standing()
    original = measure(frames, calibration, "oblique")
    for f in frames + calibration:
        for p in f["world"]:
            v = rotate(rotate(p[:3], [1, 0, 0], 25), [0, 0, 1], 35)
            p[:3] = [2.3 * v[i] + [4, 2, -3][i] for i in range(3)]
    assert measure(frames, calibration, "oblique") == pytest.approx(original, abs=1e-5)


def test_poor_tracking_degenerate_geometry_and_missing_calibration():
    assert measure(cycle(), [], "front") is None
    assert measure(cycle()[:7], standing(), "front") is None
    for field in (3, 4):
        frames = cycle()
        for f in frames[:10]:
            f["world"][28][field] = .1
        assert measure(frames, standing(), "front") is None
    frames = cycle()
    for f in frames[:10]:
        f["n_poses"] = 2
    assert measure(frames, standing(), "front") is None
    bad = standing()
    for f in bad:
        f["world"][24][:3] = list(f["world"][23][:3])
    assert measure(cycle(), bad, "front") is None
    frames = cycle()
    for f in frames[:10]:
        f["world"][26][0] = float("nan")
    assert measure(frames, standing(), "front") is None


def test_one_tracking_spike_does_not_set_range_or_knee_cue():
    frames = cycle(peak=8)
    frames[8] = frame(t=1800, elevation=80)
    assert measure(frames, standing(), "front")["too_low"] > .35
    frames = cycle()
    frames[20] = frame(t=3000, elevation=40, knee_bend=70)
    assert measure(frames, standing(), "front")["knee_bent"] == 0


def test_still_and_ambiguous_motion_do_not_invent_a_moving_leg():
    still = [frame(t=1000 + i * 100) for i in range(20)]
    assert measure(still, standing(), "front") == {"too_low": 1.}
    assert measure(still, standing(), "side") is None
    frames = cycle()
    left = cycle(side="left")
    for right, other in zip(frames, left):
        for j in (25, 27):
            right["world"][j] = other["world"][j]
    assert measure(frames, standing(), "front") is None


def test_forward_only_motion_gets_direction_cue_before_range():
    frames = cycle()
    for i, f in enumerate(frames):
        f["world"] = frame(elevation=40 * sin(i * 3.141592653589793 / 40), forward=90)["world"]
    result = FeedbackEngine(choose=lambda options: options[0]).evaluate(payload(frames), rep())
    assert result["selected"] == "leg_forward"


def test_registry_classifier_gate_cues_and_threshold_overrides():
    engine = FeedbackEngine(choose=lambda options: options[0])
    p = payload(cycle(knee_bend=45))
    assert engine.evaluate(p, rep(correct=True))["reason"] == "classifier_not_incorrect"
    result = engine.evaluate(p, rep())
    assert result["selected"] == "knee_bent"
    assert result["summary"] in RESPONSES["knee_bent"]
    assert result["source"] == "heuristic"
    assert engine.evaluate(p, rep()) is result
    relaxed = FeedbackEngine(Config(thresholds={"knee_bent": 1.}))
    assert relaxed.evaluate(p, rep())["selected"] is None


@pytest.mark.parametrize("direction,issue,opposite", [(50, "leg_forward", "knee_back"), (-50, "knee_back", "leg_forward")])
def test_forward_and_backward_drift_are_distinct(direction, issue, opposite):
    p = payload(cycle(forward=direction))
    result = FeedbackEngine(choose=lambda options: options[0]).evaluate(p, rep())
    assert result["selected"] == issue
    assert result["scores"][opposite] == 0
    assert result["summary"] in RESPONSES[issue]


def test_three_reference_personalization_unclipped_scores_and_accommodation():
    engine = FeedbackEngine(Config(failed_attempts=3, accommodation_reps=2), choose=lambda options: options[0])
    reference = payload(cycle(peak=8))
    profile = engine.baseline_profile([(reference, rep(i)) for i in range(3)])
    assert profile["rep_count"] == 3
    assert profile["scores"]["too_low"] > .35
    assert engine.evaluate(reference, rep(), baseline=profile)["selected"] is None
    severe = payload(cycle(hike=.2))
    assert engine.measure_rep(severe, rep())["hip_hike"] > 1
    assert measure(cycle(hike=.2), standing(), "front")["hip_hike"] == 1
    for i in range(3):
        result = engine.evaluate(severe, rep(i))
        assert result["selected"] == "hip_hike"
    assert result["accommodation_starts_next_rep"] == "hip_hike"
    assert engine.evaluate(severe, rep(3))["accepted_with_accommodation"]
    assert engine.evaluate(severe, rep(5))["selected"] == "hip_hike"
    other = {**severe, "session_id": "other-set"}
    assert engine.evaluate(other, rep(3))["selected"] == "hip_hike"


def test_tolerances_and_response_registry():
    assert all(len(options) >= 2 for options in RESPONSES.values())
    assert measure(cycle(peak=8), standing(), "front", tolerances=Tolerances(minimum_abduction_deg=5))["too_low"] == 0
    for changes in ({"knee_scale_deg": 0}, {"minimum_axis_alignment": 2}, {"minimum_abduction_deg": float("nan")}):
        with pytest.raises(ValueError):
            Tolerances(**changes)


@pytest.mark.parametrize("side", ["left", "right"])
def test_low_twenty_five_degree_lift_fails_but_thirty_five_degree_lift_passes(side):
    engine = FeedbackEngine(choose=lambda options: options[0])
    low = engine.evaluate(payload(cycle(peak=25, side=side)), rep())
    assert low["selected"] == "too_low"
    assert low["scores"]["too_low"] > .35
    good = engine.evaluate({**payload(cycle(peak=35, side=side)), "session_id": "higher"}, rep())
    assert good["selected"] is None


def test_repeating_low_lifts_does_not_automatically_waive_the_height_requirement():
    engine = FeedbackEngine()
    p = payload(cycle(peak=20))
    for index in range(9):
        feedback = engine.evaluate(p, rep(index))
        assert feedback["selected"] == "too_low"
        assert not feedback["accepted_with_accommodation"]
        assert "accommodation_starts_next_rep" not in feedback


def test_height_review_blocks_a_classifier_pass_and_is_stable_on_repeated_snapshots(monkeypatch):
    sys.path.insert(0, str(ROOT / "form-analysis-model"))
    from form_analysis.session_analysis import SessionAnalysis
    monkeypatch.setenv("FORM_HEURISTIC_ONLY", "true")
    monkeypatch.setenv("FORM_FAST_LIVE_ENABLED", "true")
    analysis = SessionAnalysis(feedback_mode="heuristic")
    try:
        low = rep(correct=True)
        low["assessment"].update(assessment_basis="exercise_classifier", needs_review=False, probability_correct=.99)
        summary = {"reps": [low]}
        p = payload(cycle(peak=25))
        analysis.attach_heuristic_feedback(summary, p)
        a = low["assessment"]
        assert a["classifier_predicted_correct"] is True
        assert a["predicted_correct"] is False
        assert a["needs_review"] is True
        assert a["height_review_status"] == "failed"
        assert a["heuristic_feedback"]["selected"] == "too_low"
        result = dict(a)
        analysis.attach_heuristic_feedback(summary, p)
        assert a == result
        good = rep(index=1, correct=True)
        analysis.attach_heuristic_feedback({"reps": [good]}, payload(cycle(peak=35)))
        assert good["assessment"]["predicted_correct"] is True
    finally:
        analysis.feedback_runtime.close()
