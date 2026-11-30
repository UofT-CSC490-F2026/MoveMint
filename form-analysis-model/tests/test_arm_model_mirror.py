"""The classifier must agree for a rep and references reflected together."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.exercise_model import build_table, fit
from data_pipeline.shared.arm_features import arm_measurements
from data_pipeline.tests.test_arm_features import rep
from data_pipeline.tests.test_arm_mirror import mirror
from test_exercise_model import rows


def test_classifier_inputs_probability_verdict_and_cause_are_mirror_invariant():
    model = fit(build_table(rows(), "shoulder_abduction"), "shoulder_abduction", input_version="exercise_measurements_v4")
    verdicts = set()
    for side in ("left", "right"):
        reference_frames = [rep(peak=150 + offset, side=side) for offset in (-2, 0, 2)]
        references = [arm_measurements(f)[0] for f in reference_frames]
        mirrored_refs = [arm_measurements(mirror(f))[0] for f in reference_frames]
        for faults in ({}, {"peak": 75}, {"elbow_bend": 45}, {"forward": 50},
                       {"forward": -50}, {"hike": .08}, {"lean": 20},
                       {"peak": 75, "elbow_bend": 30, "forward": 25, "hike": .05, "lean": 15}):
            frames = rep(side=side, **faults)
            a = model.predict(arm_measurements(frames)[0], references)
            b = model.predict(arm_measurements(mirror(frames))[0], mirrored_refs)
            assert b["inputs"] == pytest.approx(a["inputs"], abs=1e-9)
            assert b["probability"] == pytest.approx(a["probability"], abs=1e-12)
            assert (b["incorrect"], b["cause"]) == (a["incorrect"], a["cause"])
            verdicts.add(a["incorrect"])
    assert verdicts == {False, True}
