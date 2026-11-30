"""Attempt detection must allow coaching shallow raises without counting tracking spikes."""
import pytest

from data_pipeline.adapters.frontend import clean_frames
from data_pipeline.shared.abduction_live import segment_exercise
from data_pipeline.tests.abduction_fixtures import abduction_payload


def leg_payload(peak=35, **kwargs):
    return abduction_payload("side_leg_raise", peak=peak, **kwargs)


def segments(payload):
    frames, _ = clean_frames("tracking", payload["frames"])
    return segment_exercise([f for f in frames if f["timestamp_ms"] >= 3000], "side_leg_raise",
                            calibration_frames=[f for f in frames if f["timestamp_ms"] < 3000],
                            side=payload["side"])


@pytest.mark.parametrize("side", ["left", "right"])
def test_shallow_raises_reach_assessment(side):
    assert len(segments(leg_payload(8, side=side))) == 3


def test_tracking_spike_is_not_a_completed_attempt():
    payload = leg_payload(0, reps=1)
    spike = leg_payload(35, reps=1)["frames"][94]
    payload["frames"][94] = spike
    assert segments(payload) == []


def test_brief_dropout_preserves_cycle_but_long_gap_does_not():
    payload = leg_payload(reps=1)
    payload["frames"][94]["world"][26][3] = .1
    assert len(segments(payload)) == 1
    payload["frames"] = [f for f in payload["frames"] if not 4500 <= f["t_ms"] <= 5000]
    assert segments(payload) == []


def test_first_raise_can_start_immediately_after_calibration():
    payload = leg_payload(reps=1)
    payload["frames"] = [f for f in payload["frames"] if not 3000 <= f["t_ms"] < 3700]
    for frame in payload["frames"]:
        if frame["t_ms"] >= 3700:
            frame["t_ms"] -= 700
    assert len(segments(payload)) == 1


def test_consecutive_raises_do_not_need_an_extra_pause_between_reps():
    payload = leg_payload(reps=3, rest_frames=0)
    # Supply the final return hold, as a streaming request would.
    last = payload["frames"][-1]
    payload["frames"] += [{**last, "t_ms": last["t_ms"] + i * 50} for i in range(1, 6)]
    assert len(segments(payload)) == 3


@pytest.mark.parametrize("offset", [6, 7, 8])
def test_one_raise_followed_by_standing_offset_does_not_generate_more_reps(offset):
    payload = leg_payload(reps=1)
    held = leg_payload(offset, reps=1)["frames"][94]
    payload["frames"] = [f for f in payload["frames"] if f["t_ms"] < 5650]
    payload["frames"] += [{**held, "t_ms": t} for t in range(5650, 18000, 50)]
    assert len(segments(payload)) == 1


def test_fresh_lift_after_offset_return_counts_again():
    payload = leg_payload(reps=1)
    held = leg_payload(7, reps=1)["frames"][94]
    payload["frames"] = [f for f in payload["frames"] if f["t_ms"] < 5650]
    payload["frames"] += [{**held, "t_ms": t} for t in range(5650, 10000, 50)]
    for frame in leg_payload(reps=1)["frames"]:
        if frame["t_ms"] >= 3000:
            payload["frames"].append({**frame, "t_ms": frame["t_ms"] + 7000})
    assert len(segments(payload)) == 2
