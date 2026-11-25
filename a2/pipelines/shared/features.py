"""Per-rep signals and features for gold GoldRepFeatures and GoldRepBaseline.

Input frames are silver PoseFrame rows (dicts) for one rep window. Joints are
selected by joint_id. A missing joint leaves dependent features NULL (None);
nothing is zero-filled. Time comes from timestamp_ms, never an assumed rate.
"""

from collections import defaultdict
import math

import numpy as np
from scipy.signal import savgol_filter

from .gold_schema import BASELINE_METHOD, BASELINE_VERSION
from .schema import MIN_VISIBILITY


REQUIRED_JOINTS = (11, 12, 23, 24, 25, 26, 27, 28)
COMMON_JOINTS = (11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)
_COMMON_JOINT_SET = frozenset(COMMON_JOINTS)
UP = np.array((0.0, -1.0, 0.0))  # y is down in MediaPipe world coordinates
MIN_DURATION_MS = 500  # duration, not frame count; frame rates vary by source
MIN_DETECTION_RATE = 0.9
MAX_GAP_FRAMES = 3
UNIFORM_TOLERANCE = 0.2  # frame-interval spread allowed, as a fraction of the median
SAVGOL_WINDOW = 7
SAVGOL_ORDER = 2
MIN_JERK_AMPLITUDE_M = 1e-3
MIN_LEG_VISIBLE_FRAC = 0.5  # below this, a leg counts as hidden (e.g. the far leg in a side view)
N_CALIBRATION_REPS = 3  # first usable reps per person form the label-free baseline
MIN_ROM_FOR_NORM_DEG = 1.0

FEATURE_CONSTANTS = {
    "required_joints": ",".join(map(str, REQUIRED_JOINTS)),
    "min_duration_ms": str(MIN_DURATION_MS),
    "min_visibility": str(MIN_VISIBILITY),
    "min_detection_rate": str(MIN_DETECTION_RATE),
    "max_gap_frames": str(MAX_GAP_FRAMES),
    "uniform_tolerance": str(UNIFORM_TOLERANCE),
    "savgol": f"window={SAVGOL_WINDOW},order={SAVGOL_ORDER}",
    "min_leg_visible_frac": str(MIN_LEG_VISIBLE_FRAC),
    "n_calibration_reps": str(N_CALIBRATION_REPS),
}

# (hip, knee, ankle) and same-side shoulder per leg, by MediaPipe joint_id.
_LEGS = {"left": (23, 25, 27, 11), "right": (24, 26, 28, 12)}
_TRUNK_JOINTS = (11, 12, 23, 24)
SIGNAL_LEGS = ("both", "left", "right")

FEATURE_NAMES = (
    "rise_frac", "knee_angle_min_deg", "knee_angle_max_deg", "knee_rom_deg",
    "knee_peak_velocity_dps", "knee_peak_velocity_norm", "hip_angle_min_deg", "hip_angle_max_deg",
    "hip_rom_deg", "trunk_lean_max_deg", "pelvis_rise_m", "knee_asymmetry_mean_deg",
    "knee_asymmetry_max_deg", "jerk_norm",
)


def angle(a, b, c):
    """Degrees between a-b and c-b, row-wise for (n, 3) arrays."""
    u, v = np.asarray(a) - np.asarray(b), np.asarray(c) - np.asarray(b)
    cos = np.sum(u * v, axis=-1) / (np.linalg.norm(u, axis=-1) * np.linalg.norm(v, axis=-1))
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def landmark_array(frames):
    """(n_frames, 33, 3) world positions; NaN for absent or low-visibility joints."""
    positions = np.full((len(frames), 33, 3), np.nan)
    detected = np.zeros(len(frames), dtype=bool)
    for i, frame in enumerate(frames):
        detected[i] = bool(frame["pose_detected"])
        for landmark in frame.get("world_landmarks") or ():
            joint = landmark["joint_id"]
            visibility = landmark.get("visibility")
            if joint not in _COMMON_JOINT_SET or (visibility is not None and visibility < MIN_VISIBILITY):
                continue
            point = (landmark["x"], landmark["y"], landmark["z"])
            # This is the per-landmark hot path. Avoid a generator/all call for
            # each point, retaining the same null and nonfinite rejection.
            x, y, z = point
            if (x is not None and y is not None and z is not None
                    and math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                positions[i, joint] = point
    positions[~detected] = np.nan
    return positions, detected


def _fill_short_gaps(values):
    """Linearly interpolate interior NaN runs of at most MAX_GAP_FRAMES; never extrapolate."""
    values = values.copy()
    finite = np.flatnonzero(np.isfinite(values))
    if len(finite) == len(values):
        return values
    for left, right in zip(finite[:-1], finite[1:]):
        if 1 < right - left <= MAX_GAP_FRAMES + 1:
            values[left + 1:right] = np.interp(np.arange(left + 1, right), (left, right),
                                               (values[left], values[right]))
    return values


def _prepare(values, t_s):
    """Gap-fill, drop NaN, resample to a uniform grid if needed, then smooth."""
    values = _fill_short_gaps(values)
    keep = np.isfinite(values)
    t, y = t_s[keep], values[keep]
    resampled = False
    if len(y) >= 3:
        dt = np.diff(t)
        median = float(np.median(dt))
        if median > 0 and dt.max() - dt.min() > UNIFORM_TOLERANCE * median:
            grid = np.arange(t[0], t[-1] + median / 2, median)
            y, t, resampled = np.interp(grid, t, y), grid, True
    if len(y) >= 5:
        window = min(SAVGOL_WINDOW, len(y) if len(y) % 2 else len(y) - 1)
        y = savgol_filter(y, window, SAVGOL_ORDER)
    return t, y, resampled


def _value(number):
    return float(number) if number is not None and math.isfinite(number) else None


def choose_signal_leg(positions):
    """both, or the one visible leg when the other is hidden in most frames (side view)."""
    seen = {leg: float(np.mean(np.all(np.isfinite(positions[:, list(joints[:3]), :]), axis=(1, 2))))
            if len(positions) else 0.0 for leg, joints in _LEGS.items()}
    if min(seen.values()) >= MIN_LEG_VISIBLE_FRAC or max(seen.values()) == 0:
        return "both"
    return max(seen, key=seen.get)


def required_joints(leg):
    """Shoulders and hips always; the knee and ankle of each leg the signals use."""
    legs = _LEGS.values() if leg == "both" else (_LEGS[leg],)
    return tuple(sorted({11, 12, 23, 24} | {j for hip, knee, ankle, _ in legs for j in (knee, ankle)}))


def knee_signal(positions, t_s):
    """(t_s, smoothed knee angle) for a whole recording, for rep segmentation.

    Each frame averages whichever legs are present, so a leg hidden for part of a
    session (turning side-on) doesn't blank the signal; per-rep features still use
    choose_signal_leg.
    """
    with np.errstate(invalid="ignore", divide="ignore"):
        knees = np.array([angle(positions[:, hip], positions[:, knee], positions[:, ankle])
                          for hip, knee, ankle, _ in _LEGS.values()])
    present = np.isfinite(knees)
    knee = np.where(present.any(axis=0), np.nansum(knees, axis=0) / np.maximum(present.sum(axis=0), 1), np.nan)
    t, knee, _ = _prepare(knee, t_s)
    return t, knee


def _signals(positions, t_s, leg):
    """Smoothed knee, hip, trunk-lean and hip-height signals with their time bases."""
    def present(joints):
        return np.all(np.isfinite(positions[:, list(joints), :]), axis=(1, 2))

    def masked(signal, joints):
        return np.where(present(joints), signal, np.nan)

    p = positions
    legs = ("left", "right") if leg == "both" else (leg,)
    knees = {side: angle(p[:, _LEGS[side][0]], p[:, _LEGS[side][1]], p[:, _LEGS[side][2]]) for side in legs}
    hips = {side: angle(p[:, _LEGS[side][3]], p[:, _LEGS[side][0]], p[:, _LEGS[side][1]]) for side in legs}
    knee_joints = {j for side in legs for j in _LEGS[side][:3]}  # hip, knee, ankle
    hip_joints = {j for side in legs for j in _LEGS[side]}  # plus the same-side shoulder
    trunk = np.mean(p[:, [11, 12]], axis=1) - np.mean(p[:, [23, 24]], axis=1)
    norm = np.linalg.norm(trunk, axis=1)
    lean = np.degrees(np.arccos(np.clip(trunk @ UP / norm, -1.0, 1.0)))
    # Hips are the per-frame origin, so hip height above the ankles stands in for pelvis height.
    ankles = [_LEGS[side][2] for side in legs]
    height = np.mean(p[:, ankles, 1], axis=1) - np.mean(p[:, [23, 24], 1], axis=1)
    raw = {
        "knee": masked(np.mean(list(knees.values()), axis=0), knee_joints),
        "hip": masked(np.mean(list(hips.values()), axis=0), hip_joints),
        "lean": masked(lean, _TRUNK_JOINTS),
        "height": masked(height, set(ankles) | {23, 24}),
    }
    if leg == "both":  # asymmetry needs both legs; NULL for one-leg (side-view) reps
        raw["asymmetry"] = masked(np.abs(knees["left"] - knees["right"]), knee_joints)
    prepared = {name: _prepare(signal, t_s) for name, signal in raw.items()}
    return prepared, any(resampled for _, _, resampled in prepared.values())


def time_to_peak_frac(signal, *, flexion=True):
    """Fraction of the rep at the knee minimum (flexion) or maximum (extension); analysis only."""
    if len(signal) < 2:
        return None
    index = np.argmin(signal) if flexion else np.argmax(signal)
    return float(index / (len(signal) - 1))


def rise_phase(knee, t):
    """(start_posture, rise_duration_s) for the stand-up phase: deepest bend -> full extension.

    Reps that start standing (UI-PRMD) rise after their deepest bend; reps that start
    seated (YouTube) rise to their highest extension first. NULLs for flat signals.
    """
    if len(knee) < 3 or knee.max() - knee.min() < MIN_ROM_FOR_NORM_DEG:
        return None, None
    standing = knee[0] >= (knee.min() + knee.max()) / 2
    if standing:
        low = int(np.argmin(knee))
        high = low + int(np.argmax(knee[low:]))
    else:
        high = int(np.argmax(knee))
        low = int(np.argmin(knee[:high + 1]))
    rise = float(t[high] - t[low]) if high > low else None
    return ("standing" if standing else "seated"), rise


def rep_signals(frames):
    """(signals, resampled, signal_leg) for one rep's sorted PoseFrame rows.

    signals maps knee, hip, lean, height (and asymmetry when both legs are used) to
    (t_s, smoothed values, resampled) on that signal's own time base. This is the
    input to features_from_signals, so callers can change signals before measuring.
    """
    positions, _ = landmark_array(frames)
    t_s = np.array([frame["timestamp_ms"] for frame in frames], dtype=float) / 1000.0
    leg = choose_signal_leg(positions)
    with np.errstate(invalid="ignore", divide="ignore"):  # NaN joints propagate to NaN signals
        signals, resampled = _signals(positions, t_s, leg)
    return signals, resampled, leg


def features_from_signals(signals, duration_ms):
    """FEATURE_NAMES plus rise_duration_ms and start_posture, measured from rep signals.

    signals has the shape rep_signals returns; duration_ms is the rep window length.
    Missing signals leave their features NULL.
    """
    values = dict.fromkeys(FEATURE_NAMES)
    values.update(rise_duration_ms=None, start_posture=None)
    t, knee, _ = signals["knee"]
    if len(knee):
        rom = knee.max() - knee.min()
        values.update(knee_angle_min_deg=knee.min(), knee_angle_max_deg=knee.max(), knee_rom_deg=rom)
        posture, rise_s = rise_phase(knee, t)
        values["start_posture"] = posture
        if rise_s is not None:
            values["rise_duration_ms"] = int(round(rise_s * 1000))
            values["rise_frac"] = min(rise_s * 1000 / duration_ms, 1.0) if duration_ms > 0 else None
        if len(knee) >= 2:
            velocity = np.max(np.abs(np.gradient(knee, t)))
            values["knee_peak_velocity_dps"] = velocity
            if rom >= MIN_ROM_FOR_NORM_DEG:  # dimensionless: comparable across slow and fast movers
                values["knee_peak_velocity_norm"] = velocity * (duration_ms / 1000.0) / rom
    if "asymmetry" in signals:
        _, asymmetry, _ = signals["asymmetry"]
        if len(asymmetry):
            values.update(knee_asymmetry_mean_deg=asymmetry.mean(), knee_asymmetry_max_deg=asymmetry.max())
    _, hip, _ = signals["hip"]
    if len(hip):
        values.update(hip_angle_min_deg=hip.min(), hip_angle_max_deg=hip.max(),
                      hip_rom_deg=hip.max() - hip.min())
    _, lean, _ = signals["lean"]
    if len(lean):
        values["trunk_lean_max_deg"] = lean.max()
    t, height, _ = signals["height"]
    if len(height):
        rise = height.max() - height.min()
        values["pelvis_rise_m"] = rise
        if rise >= MIN_JERK_AMPLITUDE_M and len(height) >= 5:
            jerk = np.gradient(np.gradient(np.gradient(height, t), t), t)
            integral = np.trapezoid(jerk ** 2, t)
            duration_s = duration_ms / 1000.0
            if integral > 0 and duration_s > 0:
                values["jerk_norm"] = math.log(duration_s ** 5 / rise ** 2 * integral)
    for name in FEATURE_NAMES:
        values[name] = _value(values[name])
    return values


def compute_rep_features(frames, start_ms, end_ms):
    """Return (feature values dict, resampled flag) for one rep's sorted PoseFrame rows."""
    duration_ms = int(end_ms - start_ms)
    n_frames = len(frames)
    positions, _ = landmark_array(frames)
    leg = choose_signal_leg(positions)
    required = list(required_joints(leg))
    usable = np.all(np.isfinite(positions[:, required, :]), axis=(1, 2))
    detection_rate = float(usable.mean()) if n_frames else 0.0
    joint_seen = np.any(np.isfinite(positions[:, required, 0]), axis=0)

    # A joint missing everywhere is reported before the detection rate it also lowers.
    reason = None
    if duration_ms < MIN_DURATION_MS:
        reason = "too_short"
    elif n_frames and not joint_seen.all():
        reason = "missing_joint"
    elif detection_rate < MIN_DETECTION_RATE:
        reason = "low_detection_rate"

    values = dict.fromkeys(FEATURE_NAMES)
    values.update(rep_duration_ms=duration_ms, rise_duration_ms=None, start_posture=None,
                  signal_leg=leg, n_frames=n_frames, detection_rate=detection_rate,
                  is_usable=reason is None, exclusion_reason=reason, was_resampled=False)
    if not n_frames:
        return values, False
    # Quality checks already built positions and selected the signal leg. Reuse
    # them rather than converting every landmark a second time via rep_signals.
    t_s = np.array([frame["timestamp_ms"] for frame in frames], dtype=float) / 1000.0
    with np.errstate(invalid="ignore", divide="ignore"):
        signals, resampled = _signals(positions, t_s, leg)
    values.update(features_from_signals(signals, duration_ms))
    values["was_resampled"] = bool(resampled)
    return values, resampled


def _median(values):
    values = [value for value in values if value is not None]
    return float(np.median(values)) if values else None


def build_baselines(feature_rows):
    """Per (participant_id, exercise_id): the first N_CALIBRATION_REPS usable reps. Labels are never read.

    Reps are taken in (recording_id, rep_index) order, the closest stand-in for time order.
    """
    groups = defaultdict(list)
    for row in feature_rows:
        groups[(row["participant_id"], row["exercise_id"])].append(row)
    baselines = []
    for (participant_id, exercise_id), rows in sorted(groups.items()):
        usable = sorted((row for row in rows if row["is_usable"]),
                        key=lambda row: (row["recording_id"], row["rep_index"]))
        used = usable[:N_CALIBRATION_REPS]
        duration = _median(row["rep_duration_ms"] for row in used)
        roms = [row["knee_rom_deg"] for row in used if row["knee_rom_deg"] is not None]
        baselines.append({
            "participant_id": participant_id,
            "exercise_id": exercise_id,
            "baseline_version": BASELINE_VERSION,
            "baseline_method": BASELINE_METHOD,
            "n_reps_used": len(used),
            "knee_rom_ref_deg": _median(row["knee_rom_deg"] for row in used),
            "knee_rom_max_ref_deg": max(roms) if roms else None,
            "hip_rom_ref_deg": _median(row["hip_rom_deg"] for row in used),
            "trunk_lean_ref_deg": _median(row["trunk_lean_max_deg"] for row in used),
            "knee_asymmetry_ref_deg": _median(row["knee_asymmetry_max_deg"] for row in used),
            "rep_duration_ref_ms": None if duration is None else int(round(duration)),
        })
    return baselines


def apply_baselines(feature_rows, baselines):
    """Fill the person-relative features in place; NULL without a usable reference."""
    by_key = {(row["participant_id"], row["exercise_id"]): row for row in baselines}

    def ratio(value, reference, scale=1.0):
        return None if value is None or not reference else float(value / reference * scale)

    def delta(value, reference):
        return None if value is None or reference is None else float(value - reference)

    for row in feature_rows:
        baseline = by_key.get((row["participant_id"], row["exercise_id"]), {})
        row["knee_rom_ratio_to_baseline"] = ratio(row["knee_rom_deg"], baseline.get("knee_rom_ref_deg"))
        row["rep_duration_ratio_to_baseline"] = ratio(row["rep_duration_ms"],
                                                      baseline.get("rep_duration_ref_ms"))
        row["knee_rom_pct_of_person_max"] = ratio(row["knee_rom_deg"], baseline.get("knee_rom_max_ref_deg"), 100.0)
        row["trunk_lean_delta_deg"] = delta(row["trunk_lean_max_deg"], baseline.get("trunk_lean_ref_deg"))
        row["knee_asymmetry_delta_deg"] = delta(row["knee_asymmetry_max_deg"],
                                                baseline.get("knee_asymmetry_ref_deg"))
    return feature_rows
