"""Versioned, optional movement measurements from a single rep's world landmarks.

No correctness rules: events locate measurements, not confirmed mistakes. All
positions are relative to the body/feet; hip-centred coordinates are not global
translation. Missing/occluded chains remain null. The v1 gold schema is unchanged.
"""

from collections import defaultdict
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .features import UP, angle, _prepare, compute_rep_features
from .schema import MIN_VISIBILITY

VERSION = "movement_v3"
# name -> (readable label, unit, supporting MediaPipe joints)
SPECS = {
    "standing_knee_deg": ("Knee angle at the standing endpoint", "deg", (23, 24, 25, 26, 27, 28)),
    "standing_hip_deg": ("Hip angle at the standing endpoint", "deg", (11, 12, 23, 24, 25, 26)),
    "standing_trunk_lean_deg": ("Trunk lean at the standing endpoint", "deg", (11, 12, 23, 24)),
    "trunk_lateral_max_deg": ("Maximum lateral trunk lean", "deg", (11, 12, 23, 24)),
    "rise_time_fraction": ("Fraction of the rep spent rising", "fraction", ()),
    "trunk_knee_peak_lag_fraction": ("Trunk/knee peak-speed timing difference", "fraction", (11, 12, 23, 24, 25, 26, 27, 28)),
    "knee_velocity_peak_count": ("Number of knee movement speed peaks", "count", (23, 24, 25, 26, 27, 28)),
    "knee_pause_fraction": ("Low-speed fraction during rising", "fraction", (23, 24, 25, 26, 27, 28)),
    "pelvis_jerk_norm": ("Normalized pelvis movement jerk", "dimensionless", (23, 24, 27, 28)),
    "standing_sway_norm": ("Trunk movement relative to feet near the standing endpoint", "body lengths", (11, 12, 23, 24, 27, 28)),
    "stance_width_norm": ("Initial stance width", "hip widths", (23, 24, 27, 28)),
    "foot_stagger_norm": ("Initial forward/backward foot offset", "leg lengths", (23, 24, 27, 28)),
    "foot_spacing_change_norm": ("Maximum change in relative foot spacing", "leg lengths", (23, 24, 27, 28)),
}
for side, hip, knee, ankle, shoulder, elbow, wrist, heel, toe in (
    ("left", 23, 25, 27, 11, 13, 15, 29, 31),
    ("right", 24, 26, 28, 12, 14, 16, 30, 32),
):
    for suffix, label, unit, joints in (
        ("knee_rom_deg", "knee range", "deg", (hip, knee, ankle)),
        ("knee_speed_norm", "normalized peak knee speed", "dimensionless", (hip, knee, ankle)),
        ("knee_peak_time_fraction", "peak knee-speed time within rep", "fraction", (hip, knee, ankle)),
        ("foot_angle_deg", "initial foot angle relative to body forward", "deg", (23, 24, heel, toe)),
        ("heel_rise_norm", "heel-to-toe height increase from rep start", "foot lengths", (heel, toe)),
        ("arm_excursion_norm", "wrist excursion relative to shoulder", "torso lengths", (shoulder, wrist, 23, 24)),
        ("hand_thigh_distance_norm", "minimum wrist distance to thigh segment", "thigh lengths", (wrist, hip, knee)),
        # Typical wrist position in the trunk's own frame, so leaning does not move it.
        ("wrist_forward_norm", "median wrist position in front of the shoulder", "torso lengths", (shoulder, elbow, wrist, 11, 12, 23, 24)),
        ("wrist_up_norm", "median wrist height relative to the shoulder", "torso lengths", (shoulder, elbow, wrist, 11, 12, 23, 24)),
        ("wrist_out_norm", "median wrist position outward from the shoulder", "torso lengths", (shoulder, elbow, wrist, 11, 12, 23, 24)),
    ):
        SPECS[f"{side}_{suffix}"] = (f"{side.title()} {label}", unit, joints)
FEATURES = tuple(SPECS)
SCHEMA = pa.schema([pa.field("recording_id", pa.string(), nullable=False),
                    pa.field("rep_index", pa.int32(), nullable=False),
                    *[pa.field(name, pa.float64()) for name in FEATURES],
                    pa.field("movement_events_json", pa.string()),
                    pa.field("movement_feature_version", pa.string(), nullable=False)])


def compute_movement_features(frames, start_ms, end_ms):
    """Extract summaries plus timestamped extrema/approximate rise intervals.

    Each signal needs >=90% visibility and no missing gap longer than three
    frames. Unlike the legacy smoother, long occlusions are never bridged here.
    Standing endpoint is the maximum smoothed knee angle, not seat-off detection.
    """
    out = dict.fromkeys(FEATURES)
    events = []
    out.update(movement_feature_version=VERSION, movement_events_json="[]")
    if len(frames) < 5 or end_ms <= start_ms:
        return out
    t = np.array([f["timestamp_ms"] for f in frames], float) / 1000
    if np.any(np.diff(t) <= 0):
        raise ValueError("movement frames must have strictly increasing timestamps")
    p = np.full((len(frames), 33, 3), np.nan)
    for i, frame in enumerate(frames):
        if not frame["pose_detected"]:
            continue
        for j in frame.get("world_landmarks") or ():
            v = j.get("visibility")
            if v is None or v >= MIN_VISIBILITY:
                p[i, j["joint_id"]] = (j["x"], j["y"], j["z"])
    duration = (end_ms - start_ms) / 1000

    def peak(y):
        # Deterministic earliest maximum, including numerical ties after rotation
        # or translation. Symmetric speed peaks otherwise flip event timing.
        return int(np.flatnonzero(np.isclose(y, np.max(y), rtol=1e-7, atol=1e-8))[0])

    def signal(y):
        y = np.asarray(y, float)
        valid = np.isfinite(y)
        if valid.mean() < .9 or not valid[0] or not valid[-1]:
            return None
        missing = np.flatnonzero(~valid)
        if len(missing) and max(len(g) for g in np.split(missing, np.where(np.diff(missing) != 1)[0] + 1)) > 3:
            return None
        ts, ys, _ = _prepare(y, t)
        return np.interp(t, ts, ys)

    def put(name, value, index=None, interval=None):
        if value is None or not np.isfinite(value):
            return
        out[name] = float(value)
        if index is not None or interval is not None:
            a, b = interval if interval is not None else (index, index)
            events.append({"feature": name, "side": name.split("_")[0] if name.startswith(("left_", "right_")) else "both_or_unresolved",
                           "start_ms": int(round(t[a]*1000)), "end_ms": int(round(t[b]*1000)),
                           "kind": "measurement_interval" if interval else "measurement_extremum"})

    def norm(v):
        return np.linalg.norm(v, axis=-1)

    def scale(y):
        good = y[np.isfinite(y) & (y > 1e-4)]
        return float(np.median(good)) if len(good) >= .9*len(t) else np.nan

    shoulders = (p[:, 11] + p[:, 12])/2
    hips = (p[:, 23] + p[:, 24])/2
    trunk = shoulders - hips
    torso = scale(norm(trunk))
    lateral = p[:, 24] - p[:, 23]
    lateral[:, 1] = 0
    lateral = lateral / norm(lateral)[:, None]
    forward = np.cross(UP, lateral)
    # Trunk frame: up along hips->shoulders, lateral along the shoulder line.
    trunk_up = trunk / norm(trunk)[:, None]
    trunk_lateral = p[:, 12] - p[:, 11]
    trunk_lateral = trunk_lateral - np.sum(trunk_lateral*trunk_up, axis=1)[:, None]*trunk_up
    trunk_lateral = trunk_lateral / norm(trunk_lateral)[:, None]
    trunk_forward = np.cross(trunk_up, trunk_lateral)
    knee_signals, hip_signals = [], []
    for side, h, k, a, s, w, heel, toe in (("left",23,25,27,11,15,29,31), ("right",24,26,28,12,16,30,32)):
        y = signal(angle(p[:,h], p[:,k], p[:,a]))
        hy = signal(angle(p[:,s], p[:,h], p[:,k]))
        if hy is not None:
            hip_signals.append(hy)
        if y is not None:
            knee_signals.append(y)
            rom = np.ptp(y)
            velocity = np.abs(np.gradient(y, t))
            peak_i = peak(velocity)
            put(f"{side}_knee_rom_deg", rom)
            if rom >= 1:
                put(f"{side}_knee_speed_norm", velocity[peak_i]*duration/rom, peak_i)
            put(f"{side}_knee_peak_time_fraction", (t[peak_i]-start_ms/1000)/duration, peak_i)
        foot = p[:,toe] - p[:,heel]
        foot_len = scale(norm(foot))
        fy = signal(np.degrees(np.arctan2(np.abs(np.sum(foot*lateral,axis=1)), np.sum(foot*forward,axis=1))))
        if fy is not None:
            put(f"{side}_foot_angle_deg", np.median(fy[:max(1,len(t)//10)]))
        heel_height = signal((p[:,toe,1]-p[:,heel,1])/foot_len)
        if heel_height is not None:
            baseline = np.median(heel_height[:max(1,len(t)//10)])
            peak_i = peak(heel_height)
            put(f"{side}_heel_rise_norm", max(0,heel_height[peak_i]-baseline), peak_i)
        arm = p[:,w] - p[:,s]
        excursion = signal(norm(arm-arm[0])/torso)
        if excursion is not None:
            peak_i = peak(excursion)
            put(f"{side}_arm_excursion_norm", excursion[peak_i], peak_i)
        outward = -1.0 if side == "left" else 1.0
        for suffix, axis in (("forward", trunk_forward), ("up", trunk_up), ("out", outward*trunk_lateral)):
            position = signal(np.sum(arm*axis, axis=1)/torso)
            if position is not None:
                put(f"{side}_wrist_{suffix}_norm", np.median(position))
        thigh = p[:,k]-p[:,h]
        alpha = np.clip(np.sum((p[:,w]-p[:,h])*thigh,axis=1)/(norm(thigh)**2),0,1)
        distance = signal(norm(p[:,w]-(p[:,h]+alpha[:,None]*thigh))/scale(norm(thigh)))
        if distance is not None:
            peak_i = peak(-distance)
            put(f"{side}_hand_thigh_distance_norm",distance[peak_i],peak_i)
    lean = signal(np.degrees(np.arccos(np.clip(np.sum(trunk*UP,axis=1)/norm(trunk),-1,1))))
    sideways = signal(np.degrees(np.arctan2(np.abs(np.sum(trunk*lateral,axis=1)),np.sum(trunk*UP,axis=1))))
    if sideways is not None:
        peak_i = peak(sideways)
        put("trunk_lateral_max_deg", sideways[peak_i], peak_i)
    if knee_signals:
        knee = np.mean(knee_signals,axis=0)
        top = peak(knee)
        # A near-maximum contiguous window estimates the standing endpoint. A
        # full rep can start AND finish standing; do not join those two windows.
        a = b = top
        while a > 0 and knee[a-1] >= knee[top]-5:
            a -= 1
        while b < len(t)-1 and knee[b+1] >= knee[top]-5:
            b += 1
        put("standing_knee_deg", np.median(knee[a:b+1]), interval=(a,b))
        if hip_signals:
            put("standing_hip_deg",np.median(np.mean(hip_signals,axis=0)[a:b+1]),interval=(a,b))
        if lean is not None:
            put("standing_trunk_lean_deg",np.median(lean[a:b+1]),interval=(a,b))
        bottom = peak(-knee)
        rise_top = bottom + peak(knee[bottom:])
        if rise_top > bottom and knee[rise_top]-knee[bottom] >= 10:
            put("rise_time_fraction",(t[rise_top]-t[bottom])/duration,interval=(bottom,rise_top))
            v = np.abs(np.gradient(knee,t))
            rv = v[bottom:rise_top+1]
            put("knee_pause_fraction",np.mean(rv < .1*max(rv)),interval=(bottom,rise_top))
            from scipy.signal import find_peaks
            peaks, _ = find_peaks(rv,prominence=max(rv)*.15,distance=max(1,int(.15/np.median(np.diff(t)))))
            put("knee_velocity_peak_count",len(peaks),interval=(bottom,rise_top))
            if lean is not None:
                lv = np.abs(np.gradient(lean,t))[bottom:rise_top+1]
                put("trunk_knee_peak_lag_fraction",(t[bottom+peak(lv)]-t[bottom+peak(rv)])/duration)
        # Only report a standing-window proxy if at least 0.3 seconds observed.
        rel = (shoulders-(p[:,27]+p[:,28])/2)/torso
        if t[b]-t[a] >= .3 and np.isfinite(rel[a:b+1]).all():
            put("standing_sway_norm",np.max(norm(rel[a:b+1]-np.mean(rel[a:b+1],axis=0))),interval=(a,b))
    ankle_delta = p[:,28]-p[:,27]
    width = signal(np.abs(np.sum(ankle_delta*lateral,axis=1))/scale(norm(p[:,24]-p[:,23])))
    leg_len = scale((norm(p[:,23]-p[:,25])+norm(p[:,25]-p[:,27])+norm(p[:,24]-p[:,26])+norm(p[:,26]-p[:,28]))/2)
    stagger = signal(np.abs(np.sum(ankle_delta*forward,axis=1))/leg_len)
    relative_feet = np.column_stack((np.sum(ankle_delta*lateral,axis=1),np.sum(ankle_delta*forward,axis=1))) / leg_len
    change = signal(norm(relative_feet-relative_feet[0]))
    if change is not None:
        peak_i = peak(change)
        put("foot_spacing_change_norm",change[peak_i],peak_i)
    for name, y in (("stance_width_norm",width),("foot_stagger_norm",stagger)):
        if y is not None:
            put(name,np.median(y[:max(1,len(t)//10)]))
    legacy, _ = compute_rep_features(frames,start_ms,end_ms)
    # Legacy jerk can bridge long missing gaps; require complete ankle/hip chains.
    if signal((p[:,27,1]+p[:,28,1])/2-hips[:,1]) is not None:
        put("pelvis_jerk_norm",legacy["jerk_norm"])
    out["movement_events_json"] = json.dumps(events,allow_nan=False)
    return out


SIDECAR_FRAME_COLUMNS = ["recording_id", "frame_index", "timestamp_ms", "pose_detected", "world_landmarks"]


def measure_silver(silver_base, keys):
    """The movement sidecar for exactly these (recording_id, rep_index) keys, measured from silver.

    silver_base holds one folder per dataset with rep_annotations.parquet and pose_frames.parquet.
    Returns (table, [input paths read]); refuses missing or duplicate keys.
    """
    keys = set(keys)
    rows, inputs = [], []
    for directory in sorted(Path(silver_base).iterdir()):
        annotations_path = directory / "rep_annotations.parquet"
        if not annotations_path.exists():
            continue
        annotations = [row for row in pq.read_table(annotations_path).to_pylist()
                       if (row["recording_id"], row["rep_index"]) in keys]
        if not annotations:
            continue
        frame_path = directory / "pose_frames.parquet"
        frames = defaultdict(list)
        for frame in pq.read_table(frame_path, columns=SIDECAR_FRAME_COLUMNS).to_pylist():
            frames[frame["recording_id"]].append(frame)
        for recording in frames.values():
            recording.sort(key=lambda frame: frame["frame_index"])
        for rep in annotations:
            window = [frame for frame in frames[rep["recording_id"]]
                      if rep["start_frame"] <= frame["frame_index"] < rep["end_frame"]]
            rows.append({"recording_id": rep["recording_id"], "rep_index": rep["rep_index"],
                         **compute_movement_features(window, rep["start_ms"], rep["end_ms"])})
        inputs.extend((frame_path, annotations_path))
    found = [(row["recording_id"], row["rep_index"]) for row in rows]
    if len(found) != len(set(found)) or set(found) != keys:
        raise ValueError("Silver keys must match gold exactly, without duplicates")
    return pa.Table.from_pylist(rows, schema=SCHEMA), inputs
