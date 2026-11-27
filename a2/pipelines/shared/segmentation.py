"""Automatic sit-to-stand rep segmentation from the smoothed knee angle.

A two-threshold state machine with hysteresis: below SEATED_MAX_DEG is seated,
above STANDING_MIN_DEG is standing, anything between is a transition. States
shorter than MIN_DWELL_S are ignored as noise. One rep per stand-up, in the
convention the recording starts in:
  - starts seated (YouTube): seated -> standing -> seated
  - starts standing (UI-PRMD, and the app, whose calibration is standing): standing -> seated -> standing
A rep runs from the moment the person leaves the first hold to the moment they
settle into the last one (the plateau edges, within PLATEAU_TOL_DEG of each hold's
extreme), so holds between reps are not counted as rep time. A trailing half
cycle (e.g. a final sit-down with no stand-up) is not a rep and is dropped.
"""

from bisect import bisect_left

import numpy as np

from .features import knee_signal, landmark_array


SEATED_MAX_DEG = 120.0
STANDING_MIN_DEG = 150.0
MIN_DWELL_S = 0.2
STAND_TOL_DEG = 15.0  # a calibrated person "stands" within this of their own standing knee angle
MIN_HYSTERESIS_DEG = 10.0  # standing threshold never drops closer than this to SEATED_MAX_DEG
PLATEAU_TOL_DEG = 2.0  # a hold ends/starts where the knee leaves/reaches this band around its extreme
MIN_ATTEMPT_RANGE_DEG = 20.0  # smaller excursions are too close to tracking jitter

SEGMENTATION_CONSTANTS = {
    "seated_max_deg": str(SEATED_MAX_DEG),
    "standing_min_deg": str(STANDING_MIN_DEG),
    "min_dwell_s": str(MIN_DWELL_S),
    "stand_tol_deg": str(STAND_TOL_DEG),
    "plateau_tol_deg": str(PLATEAU_TOL_DEG),
    "min_attempt_range_deg": str(MIN_ATTEMPT_RANGE_DEG),
}


def standing_threshold(knee_stand_ref_deg=None):
    """STANDING_MIN_DEG, lowered for a person whose calibrated standing knee is less extended."""
    if knee_stand_ref_deg is None:
        return STANDING_MIN_DEG
    return max(min(STANDING_MIN_DEG, knee_stand_ref_deg - STAND_TOL_DEG), SEATED_MAX_DEG + MIN_HYSTERESIS_DEG)


def _runs(states, t_s):
    """[state, first, last] runs of seated/standing samples lasting at least MIN_DWELL_S, merged."""
    runs = []
    for i, state in enumerate(states):
        if state is None:
            continue
        if runs and runs[-1][0] == state and runs[-1][2] == i - 1:
            runs[-1][2] = i
        else:
            runs.append([state, i, i])
    merged = []
    for run in runs:
        if t_s[run[2]] - t_s[run[1]] < MIN_DWELL_S:
            continue
        if merged and merged[-1][0] == run[0]:
            merged[-1][2] = run[2]  # a short opposite blip in between was noise
        else:
            merged.append(run)
    return merged


def _plateau_edge(knee_deg, run, *, last):
    """Last (leaving) or first (arriving) sample of a hold within PLATEAU_TOL_DEG of its extreme."""
    values = knee_deg[run[1]:run[2] + 1]
    extreme = values.max() if run[0] == "standing" else values.min()
    inside = np.flatnonzero(np.abs(values - extreme) <= PLATEAU_TOL_DEG)
    return run[1] + int(inside[-1] if last else inside[0])


def segment_reps(knee_deg, t_s, *, standing_deg=STANDING_MIN_DEG, seated_deg=SEATED_MAX_DEG,
                 include_partial=False):
    """Half-open (start, end) sample indices, one per stand-up.

    The pattern follows the first confirmed state: seated -> standing -> seated, or
    standing -> seated -> standing. Inputs are the smoothed knee angle and its times in seconds.
    include_partial relaxes the opposite endpoint to keep returned attempts for
    frontend assessment; it does not certify that the attempt was a full rep.
    """
    knee_deg, t_s = np.asarray(knee_deg, dtype=float), np.asarray(t_s, dtype=float)
    if not seated_deg < standing_deg:
        raise ValueError("seated threshold must be below the standing threshold")
    states = [None if not np.isfinite(k) else "seated" if k < seated_deg
              else "standing" if k > standing_deg else None for k in knee_deg]
    runs = _runs(states, t_s)
    if not runs:
        return []
    outer = runs[0][0]
    if include_partial:
        # Detection of an attempt must not require correct depth/extension.
        # Keep the starting hold as the anchor and relax only the opposite
        # endpoint. Gold measurements assess how far the person actually went.
        if outer == "standing":
            seated_deg = standing_deg - MIN_HYSTERESIS_DEG
        else:
            standing_deg = seated_deg + MIN_HYSTERESIS_DEG
        states = [None if not np.isfinite(k) else "seated" if k < seated_deg
                  else "standing" if k > standing_deg else None for k in knee_deg]
        runs = _runs(states, t_s)
    reps = []
    for before, middle, after in zip(runs, runs[1:], runs[2:]):
        if before[0] == after[0] == outer != middle[0]:
            start = _plateau_edge(knee_deg, before, last=True)
            end = _plateau_edge(knee_deg, after, last=False) + 1
            if include_partial:
                span = knee_deg[start:end]
                if (not np.isfinite(span).all() or np.ptp(span) < MIN_ATTEMPT_RANGE_DEG
                        or np.any(np.diff(t_s[start:end]) > MIN_DWELL_S)):
                    continue  # Do not turn jitter or a tracking gap into an attempt.
            reps.append((start, min(end, len(knee_deg) - 1)))
    return reps


def segment_frames(frames, *, standing_deg=STANDING_MIN_DEG, include_partial=False):
    """Rep boundaries for one recording's sorted PoseFrame rows.

    Returns dicts with half-open start_frame/end_frame (original frame_index) and
    start_ms/end_ms. Signal times may be resampled, so they map back to the first
    frame at or after each boundary time.
    """
    if not frames:
        return []
    positions, _ = landmark_array(frames)
    times = [frame["timestamp_ms"] for frame in frames]
    t_s = np.array(times, dtype=float) / 1000.0
    t, knee = knee_signal(positions, t_s)
    segments = []
    for start, end in segment_reps(knee, t, standing_deg=standing_deg, include_partial=include_partial):
        start_ms, end_ms = int(round(t[start] * 1000)), int(round(t[end] * 1000))
        first, last = bisect_left(times, start_ms), bisect_left(times, end_ms)
        if first < last:
            segments.append({"start_frame": frames[first]["frame_index"],
                             "end_frame": frames[last]["frame_index"] if last < len(frames)
                             else frames[-1]["frame_index"] + 1,
                             "start_ms": start_ms, "end_ms": end_ms})
    return segments
