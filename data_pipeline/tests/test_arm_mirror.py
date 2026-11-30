"""Mirror the skeleton, not the measured features, to test anatomical symmetry."""
from copy import deepcopy

import numpy as np
import pytest

from data_pipeline.shared.arm_features import arm_measurements
from data_pipeline.shared.mirror import mirror_world_landmarks
from data_pipeline.tests.test_arm_features import rep, rotate


def mirror(frames, **plane):
    return [{**f, "world_landmarks": mirror_world_landmarks(f["world_landmarks"], **plane)} for f in frames]


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("faults", [{}, {"peak": 50}, {"elbow_bend": 45}, {"forward": 50},
                                   {"forward": -50}, {"hike": .08}, {"lean": 20},
                                   {"lean": -20}, {"elbow_bend": 30, "forward": 25, "hike": .05, "lean": 15}])
def test_arm_features_preserve_values_and_reverse_side(side, faults):
    frames = rep(side=side, **faults)
    original = deepcopy(frames)
    values, detected, fraction = arm_measurements(frames)
    reflected, flipped, coverage = arm_measurements(mirror(frames))
    assert detected == side
    assert flipped == ("right" if side == "left" else "left")
    assert coverage == fraction
    assert reflected == pytest.approx(values, abs=1e-9)
    assert frames == original


def test_plane_rotation_translation_and_double_reflection():
    frames = rep(elbow_bend=30, forward=25, hike=.05, lean=15)
    axis, yaw = np.array((0., -1., 0.)), 37
    normal = rotate(np.array((1., 0., 0.)), axis, yaw)
    origin = np.array((2., .4, -3.))
    for f in frames:
        for p in f["world_landmarks"]:
            v = 1.7 * rotate(np.array([p[k] for k in "xyz"]), axis, yaw) + origin
            p.update(dict(zip("xyz", v)))
    plane = {"normal": normal, "origin": origin}
    assert arm_measurements(mirror(frames, **plane))[0] == pytest.approx(arm_measurements(frames)[0], abs=1e-9)
    twice = mirror(mirror(frames, **plane), **plane)
    for before, after in zip(frames, twice):
        for a, b in zip(before["world_landmarks"], after["world_landmarks"]):
            assert b == pytest.approx(a, abs=1e-12)


def test_anatomical_ids_confidence_and_midline_are_preserved():
    points = [{"joint_id": j, "x": .1 * j, "y": -.2, "z": .3,
               "visibility": j / 33, "presence": None} for j in range(33)]
    out = mirror_world_landmarks(points)
    assert out[13] == {**points[14], "joint_id": 13, "x": -points[14]["x"]}
    assert out[0] == {**points[0], "x": -points[0]["x"]}
    assert mirror_world_landmarks(out) == points
    assert mirror_world_landmarks(None) is None
    with pytest.raises(ValueError):
        mirror_world_landmarks(points, normal=(0, 0, 0))


def test_missing_frames_and_joints_keep_the_same_assessability():
    frames = rep()
    for f in frames[:5]:
        f.update(pose_detected=False, world_landmarks=None)
    before, side, fraction = arm_measurements(frames)
    after, flipped, coverage = arm_measurements(mirror(frames))
    assert after == pytest.approx(before, abs=1e-9)
    assert side != flipped and coverage == fraction
    for f in frames:
        if f["world_landmarks"]:
            f["world_landmarks"] = [p for p in f["world_landmarks"] if p["joint_id"] != 16]
    assert arm_measurements(mirror(frames)) == arm_measurements(frames)
