from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "form-analysis-heuristic")]

from data_pipeline.tests.frontend_fixtures import body
from form_heuristics.sit_to_stand import measure, Tolerances, RESPONSES


def frame(knee, t=0, lean=0):
    return {"t_ms": t, "n_poses": 1, "world": [list(p) + [.99, .99] for p in body(180 - knee, lean)]}


def baseline():
    return [frame(180, t=i * 100) for i in range(10)]


def cycle(end=180, bottom=90, step=100):
    knees = [180] * 5 + [170, 150, 120, bottom] + [bottom] * 5 + [120, 140, 150, end] + [end] * 5
    return [frame(knee, t=1000 + i * step) for i, knee in enumerate(knees)]


def test_initial_standing_cannot_hide_bent_finish():
    bent = measure(cycle(end=150), baseline(), "front")
    straight = measure(cycle(), baseline(), "front")
    assert bent["extension"] > .35
    assert straight["extension"] == 0


def test_standing_extension_checks_hips_and_individual_knees():
    frames = cycle()
    # Torso still forward at the final standing phase: knees alone look straight.
    for f in frames[-6:]:
        leaning = frame(180, lean=40)["world"]
        f["world"][11], f["world"][12] = leaning[11], leaning[12]
    assert measure(frames, baseline(), "front")["extension"] > .35
    frames = cycle()
    for f in frames[-6:]:
        bent = frame(140)["world"]
        f["world"][27] = bent[27]
    assert measure(frames, baseline(), "front")["extension"] > .35


def test_seated_start_cycle_uses_middle_standing_phase():
    frames = [frame(knee, t=1000 + i * 100) for i, knee in enumerate(
        [90] * 5 + [120, 150] + [180] * 5 + [150, 120] + [90] * 5)]
    assert measure(frames, baseline(), "front")["extension"] == 0


@pytest.mark.parametrize("bottom, expected", [(90, False), (70, True), (120, False)])
def test_below_right_angle_depth(bottom, expected):
    score = measure(cycle(bottom=bottom), baseline(), "front")["excessive_depth"]
    assert (score > .35) is expected


@pytest.mark.parametrize("ratio, narrow, wide", [(1., False, False), (.5, True, False), (1.6, False, True)])
def test_stance_is_relative_to_shoulders(ratio, narrow, wide):
    frames = cycle()
    for f in frames:
        for joint in (27, 28):
            f["world"][joint][0] *= ratio
    scores = measure(frames, baseline(), "front")
    assert (scores["feet_too_narrow"] > .35) is narrow
    assert (scores["feet_too_wide"] > .35) is wide
    assert "feet_too_wide" not in measure(frames, baseline(), "side")


def test_healthy_forward_transition_is_not_standing_trunk_lean():
    frames = cycle()
    for f in frames[5:15]:
        leaning = frame(120, lean=50)["world"]
        f["world"][11], f["world"][12] = leaning[11], leaning[12]
    assert measure(frames, baseline(), "front")["trunk_lean"] == 0


def test_inward_knees_and_lateral_trunk_lean():
    frames = cycle()
    for f in frames[5:16]:
        f["world"][25][0] -= .08
        f["world"][26][0] += .08
        f["world"][11][0] += .15
        f["world"][12][0] += .15
    scores = measure(frames, baseline(), "front")
    assert scores["knee_valgus"] > .35
    assert scores["lateral_lean"] > .35


def feet(frames, lift=0):
    for f in frames:
        for ankle, heel, toe in ((27, 29, 31), (28, 30, 32)):
            x, y, z = f["world"][ankle][:3]
            f["world"][heel] = [x, y - lift, z + .1, .99, .99]
            f["world"][toe] = [x, y, z - .1, .99, .99]
    return frames


def test_heel_lift_requires_visible_foot_geometry():
    scores = measure(feet(cycle(), .1), feet(baseline()), "side")
    assert scores["heel_lift"] > .35
    assert "heel_lift" not in measure(cycle(), baseline(), "side")
    hidden = feet(cycle(), .1)
    for f in hidden:
        for joint in (29, 30, 31, 32):
            f["world"][joint][3] = .1
    assert "heel_lift" not in measure(hidden, feet(baseline()), "side")


def test_fast_lowering_is_timed_separately_from_ascent():
    fast = cycle()
    slow = cycle(step=300)
    assert measure(fast, baseline(), "front")["fast_descent"] > .35
    assert measure(slow, baseline(), "front")["fast_descent"] == 0
    for f in fast[10:]:
        f["t_ms"] += 3000  # A slow ascent cannot excuse the earlier rapid descent.
    assert measure(fast, baseline(), "front")["fast_descent"] > .35


def test_stance_tolerance_can_be_overridden_and_every_score_has_responses():
    frames = cycle()
    for f in frames:
        f["world"][27][0] *= .5
        f["world"][28][0] *= .5
    relaxed = measure(frames, baseline(), "front", tolerances=Tolerances(stance_min_ratio=.4))
    assert relaxed["feet_too_narrow"] == 0
    assert all(len(RESPONSES[name]) >= 2 for name in relaxed)
    with pytest.raises(ValueError):
        Tolerances(extension_scale_deg=0)


def test_turning_away_or_missing_optional_feet_skips_unreliable_checks():
    frames = cycle()
    # Rotate the shoulder line away from the calibrated frontal direction.
    for f in frames:
        f["world"][11][:3] = [0, -.5, .1]
        f["world"][12][:3] = [0, -.5, -.1]
    result = measure(frames, baseline(), "front")
    assert "feet_too_narrow" not in result
    assert "knee_valgus" not in result
    assert "heel_lift" not in result
