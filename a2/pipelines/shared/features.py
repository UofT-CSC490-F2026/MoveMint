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
UP = np.array((0.0, -1.0, 0.0))  # y is down in MediaPipe world coordinates
MIN_DURATION_MS = 500  # duration, not frame count; frame rates vary by source
MIN_DETECTION_RATE = 0.9
MAX_GAP_FRAMES = 3
UNIFORM_TOLERANCE = 0.2  # frame-interval spread allowed, as a fraction of the median
SAVGOL_WINDOW = 7
SAVGOL_ORDER = 2
MIN_JERK_AMPLITUDE_M = 1e-3

FEATURE_CONSTANTS = {
    "required_joints": ",".join(map(str, REQUIRED_JOINTS)),
    "min_duration_ms": str(MIN_DURATION_MS),
    "min_visibility": str(MIN_VISIBILITY),
    "min_detection_rate": str(MIN_DETECTION_RATE),
    "max_gap_frames": str(MAX_GAP_FRAMES),
    "uniform_tolerance": str(UNIFORM_TOLERANCE),
    "savgol": f"window={SAVGOL_WINDOW},order={SAVGOL_ORDER}",
}

_KNEE_JOINTS = (23, 24, 25, 26, 27, 28)
_HIP_JOINTS = (11, 12, 23, 24, 25, 26)
_TRUNK_JOINTS = (11, 12, 23, 24)
_HEIGHT_JOINTS = (23, 24, 27, 28)

FEATURE_NAMES = (
    "time_to_peak_flexion_frac", "knee_angle_min_deg", "knee_angle_max_deg", "knee_rom_deg",
    "knee_peak_velocity_dps", "hip_angle_min_deg", "hip_angle_max_deg", "hip_rom_deg",
    "trunk_lean_max_deg", "pelvis_rise_m", "knee_asymmetry_mean_deg", "knee_asymmetry_max_deg",
    "jerk_norm",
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
            if joint not in COMMON_JOINTS or (visibility is not None and visibility < MIN_VISIBILITY):
                continue
            point = (landmark["x"], landmark["y"], landmark["z"])
            if all(value is not None and math.isfinite(value) for value in point):
                positions[i, joint] = point
    positions[~detected] = np.nan
    return positions, detected


def _fill_short_gaps(values):
    """Linearly interpolate interior NaN runs of at most MAX_GAP_FRAMES; never extrapolate."""
    values = values.copy()
    finite = np.flatnonzero(np.isfinite(values))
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


def _signals(positions, t_s):
    """Smoothed knee, hip, trunk-lean and hip-height signals with their time bases."""
    def present(joints):
        return np.all(np.isfinite(positions[:, joints, :]), axis=(1, 2))

    def masked(signal, joints):
        return np.where(present(list(joints)), signal, np.nan)

    p = positions
    left_knee, right_knee = angle(p[:, 23], p[:, 25], p[:, 27]), angle(p[:, 24], p[:, 26], p[:, 28])
    hip = (angle(p[:, 11], p[:, 23], p[:, 25]) + angle(p[:, 12], p[:, 24], p[:, 26])) / 2
    trunk = np.mean(p[:, [11, 12]], axis=1) - np.mean(p[:, [23, 24]], axis=1)
    norm = np.linalg.norm(trunk, axis=1)
    lean = np.degrees(np.arccos(np.clip(trunk @ UP / norm, -1.0, 1.0)))
    # Hips are the per-frame origin, so hip height above the ankles stands in for pelvis height.
    height = np.mean(p[:, [27, 28], 1], axis=1) - np.mean(p[:, [23, 24], 1], axis=1)
    raw = {
        "knee": masked((left_knee + right_knee) / 2, _KNEE_JOINTS),
        "asymmetry": masked(np.abs(left_knee - right_knee), _KNEE_JOINTS),
        "hip": masked(hip, _HIP_JOINTS),
        "lean": masked(lean, _TRUNK_JOINTS),
        "height": masked(height, _HEIGHT_JOINTS),
    }
    prepared = {name: _prepare(signal, t_s) for name, signal in raw.items()}
    return prepared, any(resampled for _, _, resampled in prepared.values())


def time_to_peak_frac(signal, *, flexion=True):
    """Fraction of the rep at the knee minimum (flexion) or maximum (extension)."""
    if len(signal) < 2:
        return None
    index = np.argmin(signal) if flexion else np.argmax(signal)
    return float(index / (len(signal) - 1))


def compute_rep_features(frames, start_ms, end_ms):
    """Return (feature values dict, resampled flag) for one rep's sorted PoseFrame rows."""
    duration_ms = int(end_ms - start_ms)
    n_frames = len(frames)
    positions, _ = landmark_array(frames)
    t_s = np.array([frame["timestamp_ms"] for frame in frames], dtype=float) / 1000.0
    usable = np.all(np.isfinite(positions[:, list(REQUIRED_JOINTS), :]), axis=(1, 2))
    detection_rate = float(usable.mean()) if n_frames else 0.0
    joint_seen = np.any(np.isfinite(positions[:, list(REQUIRED_JOINTS), 0]), axis=0)

    # A joint missing everywhere is reported before the detection rate it also lowers.
    reason = None
    if duration_ms < MIN_DURATION_MS:
        reason = "too_short"
    elif n_frames and not joint_seen.all():
        reason = "missing_joint"
    elif detection_rate < MIN_DETECTION_RATE:
        reason = "low_detection_rate"

    values = dict.fromkeys(FEATURE_NAMES)
    values.update(rep_duration_ms=duration_ms, n_frames=n_frames, detection_rate=detection_rate,
                  is_usable=reason is None, exclusion_reason=reason)
    if not n_frames:
        return values, False
    with np.errstate(invalid="ignore", divide="ignore"):  # NaN joints propagate to NaN signals
        signals, resampled = _signals(positions, t_s)

    t, knee, _ = signals["knee"]
    if len(knee):
        values.update(knee_angle_min_deg=knee.min(), knee_angle_max_deg=knee.max(),
                      knee_rom_deg=knee.max() - knee.min(),
                      time_to_peak_flexion_frac=time_to_peak_frac(knee))
        if len(knee) >= 2:
            values["knee_peak_velocity_dps"] = np.max(np.abs(np.gradient(knee, t)))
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
    return values, resampled


def _median(values):
    values = [value for value in values if value is not None]
    return float(np.median(values)) if values else None


def build_baselines(feature_rows):
    """Per (participant_id, exercise_id) medians over usable reps; labels are never read."""
    groups = defaultdict(list)
    for row in feature_rows:
        groups[(row["participant_id"], row["exercise_id"])].append(row)
    baselines = []
    for (participant_id, exercise_id), rows in sorted(groups.items()):
        used = [row for row in rows if row["is_usable"]]
        duration = _median(row["rep_duration_ms"] for row in used)
        baselines.append({
            "participant_id": participant_id,
            "exercise_id": exercise_id,
            "baseline_version": BASELINE_VERSION,
            "baseline_method": BASELINE_METHOD,
            "n_reps_used": len(used),
            "knee_rom_ref_deg": _median(row["knee_rom_deg"] for row in used),
            "hip_rom_ref_deg": _median(row["hip_rom_deg"] for row in used),
            "trunk_lean_ref_deg": _median(row["trunk_lean_max_deg"] for row in used),
            "rep_duration_ref_ms": None if duration is None else int(round(duration)),
        })
    return baselines


def apply_baselines(feature_rows, baselines):
    """Fill the person-relative features in place; NULL without a nonzero reference."""
    by_key = {(row["participant_id"], row["exercise_id"]): row for row in baselines}

    def ratio(value, reference):
        return None if value is None or not reference else float(value / reference)

    for row in feature_rows:
        baseline = by_key.get((row["participant_id"], row["exercise_id"]), {})
        row["knee_rom_pct_of_baseline"] = ratio(row["knee_rom_deg"], baseline.get("knee_rom_ref_deg"))
        row["rep_duration_ratio_to_baseline"] = ratio(row["rep_duration_ms"],
                                                      baseline.get("rep_duration_ref_ms"))
    return feature_rows
