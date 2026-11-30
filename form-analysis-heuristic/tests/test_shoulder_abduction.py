from math import cos, sin, radians, pi

import pytest

from test_side_leg_raise import frame as leg_frame, rotate, rep
from form_heuristics import Config, FeedbackEngine
from form_heuristics.shoulder_abduction import RESPONSES, Tolerances, measure


def frame(t=0, elevation=0, *, side="right", elbow_bend=0, plane=0, hike=0, lean=0):
    f = leg_frame(t)
    p = f["world"]
    for s, h, e, w, sign in (("left", 11, 13, 15, -1), ("right", 12, 14, 16, 1)):
        a, b, z = (elevation, elbow_bend, plane) if side == s else (0, 0, 0)
        arm = [sign * sin(radians(a)) * cos(radians(z)), cos(radians(a)), sin(radians(a)) * sin(radians(z))]
        forearm = rotate(arm, [arm[1], -arm[0], 0], b)
        if side == s:
            p[h][1] -= hike
        p[e] = [p[h][i] + .3 * arm[i] for i in range(3)] + [.99, .99]
        p[w] = [p[e][i] + .25 * forearm[i] for i in range(3)] + [.99, .99]
    for j in (11, 12, 13, 14, 15, 16):
        p[j][:3] = rotate(p[j][:3], [0, 0, 1], lean)
    return f


def standing():
    return [frame(i * 100) for i in range(10)]


def cycle(peak=90, *, side="right", **faults):
    return [frame(1000 + i * 100, peak * sin(i * pi / 40), side=side,
                  **{k: v * sin(i * pi / 40) for k, v in faults.items()}) for i in range(41)]


def payload(frames=None, view="oblique"):
    return {"participant_id": "person", "session_id": "arm-set", "exercise_id": "shoulder_abduction",
            "camera_view": view, "calibration": {"start_ms": 0, "end_ms": 1000},
            "frames": standing() + (cycle() if frames is None else frames)}


@pytest.mark.parametrize("side", ["left", "right"])
def test_healthy_and_deviations(side):
    good = measure(cycle(side=side), standing(), "oblique")
    assert set(good) == set(RESPONSES)
    assert all(v == 0 for v in good.values())
    for issue, faults in (("too_low", {"peak": 35}), ("elbow_bent", {"elbow_bend": 40}),
                          ("arm_plane", {"plane": 50}), ("arm_plane", {"plane": -50}),
                          ("shoulder_hike", {"hike": .08}), ("trunk_lean", {"lean": 20})):
        scores = measure(cycle(side=side, **faults), standing(), "oblique")
        assert .35 < scores[issue] <= 1, (issue, scores)


def test_views_turning_and_non_arm_landmarks():
    assert set(measure(cycle(), standing(), "front")) == {"too_low", "elbow_bent", "shoulder_hike", "trunk_lean"}
    assert set(measure(cycle(), standing(), "side")) == {"elbow_bent", "arm_plane"}
    assert set(measure(cycle(), standing())) == {"elbow_bent"}
    frames = cycle()
    for f in frames:
        for p in f["world"]:
            p[:3] = rotate(p[:3], [0, 1, 0], 60)
    assert set(measure(frames, standing(), "oblique")) == {"elbow_bent"}
    frames, calibration = cycle(), standing()
    for f in frames + calibration:
        for j in (25, 26, 27, 28):
            f["world"][j] = [float("nan")] * 5
    assert all(v == 0 for v in measure(frames, calibration, "oblique").values())


def test_rotation_translation_scale_invariance():
    frames, calibration = cycle(elbow_bend=30, plane=40, hike=.05, lean=15), standing()
    expected = measure(frames, calibration, "oblique")
    for f in frames + calibration:
        for p in f["world"]:
            rotated = rotate(rotate(p[:3], [1, 0, 0], 25), [0, 0, 1], 35)
            p[:3] = [2.3 * rotated[i] + [4, 2, -3][i] for i in range(3)]
    assert measure(frames, calibration, "oblique") == pytest.approx(expected, abs=1e-5)


def test_tracking_and_degenerate_geometry():
    assert measure(cycle(), [], "front") is None
    assert measure(cycle()[:7], standing(), "front") is None
    for field in (0, 3, 4):
        frames = cycle()
        for f in frames[:10]:
            f["world"][16][field] = float("nan") if field == 0 else .1
        assert measure(frames, standing(), "oblique") is None
    frames = cycle()
    for f in frames[:10]:
        f["n_poses"] = 2
    assert measure(frames, standing(), "oblique") is None
    calibration = standing()
    for f in calibration:
        f["world"][24] = f["world"][23][:]
    assert measure(cycle(), calibration, "oblique") is None
    frames = cycle()
    for f in frames:
        f["world"][14] = f["world"][12][:]
    assert measure(frames, standing(), "oblique") is None


def test_still_bilateral_and_spikes():
    still = [frame(1000 + i * 100) for i in range(20)]
    assert measure(still, standing(), "front") == {"too_low": 1.}
    assert measure(still, standing(), "side") is None
    frames = cycle()
    for f, other in zip(frames, cycle(side="left")):
        for j in (13, 15):
            f["world"][j] = other["world"][j]
    assert measure(frames, standing(), "oblique") is None
    frames = cycle(peak=35)
    frames[8] = frame(1800, 100)
    assert measure(frames, standing(), "front")["too_low"] > .35
    frames = cycle()
    frames[20] = frame(3000, 90, elbow_bend=70)
    assert measure(frames, standing(), "front")["elbow_bent"] == 0


def test_registry_gate_baseline_retry_and_accommodation():
    engine = FeedbackEngine(Config(accommodation_reps=2), choose=lambda options: options[0])
    p = payload(cycle(elbow_bend=45))
    assert engine.evaluate(p, rep(correct=True))["reason"] == "classifier_not_incorrect"
    result = engine.evaluate(p, rep())
    assert result["selected"] == "elbow_bent"
    assert result["summary"] in RESPONSES["elbow_bent"]
    assert engine.evaluate(p, rep()) is result
    baseline = engine.baseline_profile([(p, rep(i)) for i in range(3)])
    assert baseline["rep_count"] == 3
    assert engine.evaluate(p, rep(), baseline=baseline)["selected"] is None
    assert engine.measure_rep(p, rep())["elbow_bent"] > 1
    for i in (1, 2):
        result = engine.evaluate(p, rep(i))
    assert result["accommodation_starts_next_rep"] == "elbow_bent"
    assert engine.evaluate(p, rep(3))["accepted_with_accommodation"]
    assert engine.evaluate(p, rep(5))["selected"] == "elbow_bent"
    assert FeedbackEngine(Config(thresholds={"elbow_bent": 1.})).evaluate(p, rep())["selected"] is None


def test_override_checks_can_fail_a_rep_the_classifier_passed():
    engine = FeedbackEngine(choose=lambda options: options[0])
    bent = payload(cycle(peak=160, elbow_bend=60))
    result = engine.evaluate(bent, rep(correct=True), checks={"elbow_bent": .5})
    assert result["selected"] == "elbow_bent" and result["summary"] in RESPONSES["elbow_bent"]
    assert result["override_checks"] == {"elbow_bent": .5}
    # only the named checks can be selected, each at its own threshold
    low, engine = payload(cycle(peak=35)), FeedbackEngine()
    assert engine.evaluate(low, rep(correct=True), checks={"elbow_bent": .5})["selected"] is None
    assert FeedbackEngine().evaluate(low, rep())["selected"] == "too_low"
    slight = payload(cycle(peak=160, elbow_bend=19))
    assert .35 < FeedbackEngine().measure_rep(slight, rep())["elbow_bent"] <= .5
    assert FeedbackEngine().evaluate(slight, rep(correct=True), checks={"elbow_bent": .5})["selected"] is None
    assert FeedbackEngine().evaluate(payload(cycle(peak=160)), rep(correct=True),
                                     checks={"elbow_bent": .5})["selected"] is None


def test_tolerances():
    assert all(len(options) >= 2 for options in RESPONSES.values())
    assert measure(cycle(peak=35), standing(), "front", tolerances=Tolerances(minimum_abduction_deg=20))["too_low"] == 0
    for changes in ({"elbow_scale_deg": 0}, {"minimum_axis_alignment": 2}, {"minimum_abduction_deg": float("nan")}):
        with pytest.raises(ValueError):
            Tolerances(**changes)


def mirrored(frames):
    from data_pipeline.shared.mirror import mirror_world_landmarks
    result = []
    for f in frames:
        points = [{"joint_id": i, **dict(zip(("x", "y", "z", "visibility", "presence"), p))}
                  for i, p in enumerate(f["world"])]
        world = [[p[k] for k in ("x", "y", "z", "visibility", "presence")]
                 for p in mirror_world_landmarks(points)]
        result.append({**f, "world": world})
    return result


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("view", ["front", "side", "oblique", None])
@pytest.mark.parametrize("faults", [{}, {"peak": 35}, {"elbow_bend": 40}, {"plane": 50},
                                   {"plane": -50}, {"hike": .08}, {"lean": 20}, {"lean": -20},
                                   {"peak": 35, "elbow_bend": 30, "plane": 40, "hike": .05, "lean": 15}])
def test_mirror_preserves_raw_scores_personalization_and_cue(side, view, faults):
    frames, calibration = cycle(side=side, **faults), standing()
    a = measure(frames, calibration, view, score_limit=None)
    b = measure(mirrored(frames), mirrored(calibration), view, score_limit=None)
    assert b == pytest.approx(a, abs=1e-6)
    p = payload(frames, view=view)
    reflected = {**p, "frames": mirrored(p["frames"])}
    reference = payload(cycle(peak=60, side=side), view=view)
    mirrored_reference = {**reference, "frames": mirrored(reference["frames"])}
    engines = [FeedbackEngine(choose=lambda options: options[0]) for _ in range(2)]
    baselines = [e.baseline_profile([(r, rep(i)) for i in range(3)])
                 for e, r in zip(engines, (reference, mirrored_reference))]
    assert baselines[1] == baselines[0]
    results = [e.evaluate(r, rep(), baseline=baseline) for e, r, baseline in zip(engines, (p, reflected), baselines)]
    assert results[1] == results[0]


def test_too_low_is_relative_to_the_reference_reps():
    # Both raises clear the 80 degree floor, so unsigned scores are 0; against references
    # that reach 150 degrees, a 120 degree raise is still too low.
    engine = FeedbackEngine(choose=lambda options: options[0])
    high, low = payload(cycle(150), view="front"), payload(cycle(120), view="front")
    assert measure(cycle(120), standing(), "front")["too_low"] == 0
    baseline = engine.baseline_profile([(high, rep(i)) for i in range(3)])
    assert baseline["scores"]["too_low"] < 0
    assert engine.evaluate(high, rep(), baseline=baseline)["selected"] is None
    assert engine.evaluate(low, rep(9), baseline=baseline)["selected"] == "too_low"
