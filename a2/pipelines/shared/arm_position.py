"""Rule-based arm position for one rep: crossed, hands used for support, or free.

Wrists are measured in a body frame (hips -> shoulders is "up"), so camera tilt
and global position do not matter. Only frames where the knees are bent (seated
and early rising, where people push) decide whether the hands were used for
support. Thresholds were set on labeled YouTube senior reps and KINECAL
(arms-crossed protocol); they are engineering defaults, not clinical limits.
"""

import numpy as np
import pyarrow as pa

from .features import angle, landmark_array

VERSION = "arm_position_v1"
# The thresholds and the cue assume rising from a chair; other exercises need their own rule.
EXERCISES = ("sit_to_stand",)
POSITIONS = ("crossed", "hands_support", "free")
SUPPORT_TYPES = ("thighs", "chair")

SUPPORT_MAX_HEIGHT = 0.45  # wrist at most this many torso lengths above hip height
CROSSED_MAX_CHEST = 0.80   # wrist within this many torso lengths of the chest
CHAIR_MAX_ALONG_THIGH = 0.12  # wrist projects onto the hip end of the thigh: beside/behind the hip
BENT_MIN_WEIGHT = 0.5      # frames at least half-way from standing to the deepest bend
MIN_BENT_FRAMES = 3
MIN_OBSERVED_FRACTION = 0.5  # of bent frames; a mostly hidden wrist (side view) is left unmeasured

SIDES = {"left": (11, 15, 23, 25, 27), "right": (12, 16, 24, 26, 28)}  # shoulder, wrist, hip, knee, ankle
MEASUREMENTS = tuple(f"{side}_{name}" for side in SIDES
                     for name in ("wrist_height_norm", "wrist_chest_distance_norm", "wrist_along_thigh"))
SCHEMA = pa.schema([
    pa.field("recording_id", pa.string(), nullable=False),
    pa.field("rep_index", pa.int32(), nullable=False),
    pa.field("arm_position", pa.string()),
    pa.field("arm_support_type", pa.string()),
    *[pa.field(name, pa.float64()) for name in MEASUREMENTS],
    pa.field("arm_position_version", pa.string(), nullable=False),
])


def _median(values):
    values = values[np.isfinite(values)]
    return float(np.median(values)) if len(values) else None


def _bent_frames(p):
    """True where the knees are at least half-way from their straightest to their deepest bend."""
    knees = [angle(p[:, hip], p[:, knee], p[:, ankle]) for _, _, hip, knee, ankle in SIDES.values()]
    with np.errstate(invalid="ignore"):
        knee = np.nanmean(np.vstack(knees), axis=0) if np.isfinite(knees).any() else np.full(len(p), np.nan)
    if np.isfinite(knee).sum() < MIN_BENT_FRAMES:
        return np.zeros(len(p), bool)
    straight, deepest = np.nanmax(knee), np.nanmin(knee)
    if straight - deepest < 1:
        return np.zeros(len(p), bool)
    with np.errstate(invalid="ignore"):
        return (straight - knee) / (straight - deepest) >= BENT_MIN_WEIGHT


def measure_wrists(frames):
    """Per-side wrist measurements; None where a joint chain is not observed."""
    out = dict.fromkeys(MEASUREMENTS)
    if not frames:
        return out
    p, _ = landmark_array(frames)
    shoulders, hips = (p[:, 11] + p[:, 12]) / 2, (p[:, 23] + p[:, 24]) / 2
    trunk = shoulders - hips
    torso = _median(np.linalg.norm(trunk, axis=-1))
    bent = _bent_frames(p)
    if not torso or bent.sum() < MIN_BENT_FRAMES:
        return out
    with np.errstate(invalid="ignore", divide="ignore"):
        up = trunk / np.linalg.norm(trunk, axis=-1, keepdims=True)
        chest = shoulders - 0.25 * torso * up
        for side, (_, wrist, hip, knee, _) in SIDES.items():
            w, thigh = p[:, wrist], p[:, knee] - p[:, hip]
            if np.isfinite(w[bent]).all(axis=1).mean() < MIN_OBSERVED_FRACTION:
                continue
            along = np.clip(np.sum((w - p[:, hip]) * thigh, -1) / np.sum(thigh * thigh, -1), 0, 1)
            out[f"{side}_wrist_height_norm"] = _median(np.sum((w - hips) * up, -1)[bent] / torso)
            out[f"{side}_wrist_chest_distance_norm"] = _median(np.linalg.norm(w - chest, axis=-1) / torso)
            out[f"{side}_wrist_along_thigh"] = _median(along[bent])
    return out


def _side_position(measured, side):
    height = measured[f"{side}_wrist_height_norm"]
    chest = measured[f"{side}_wrist_chest_distance_norm"]
    along = measured[f"{side}_wrist_along_thigh"]
    if height is None or chest is None or along is None:
        return None
    if height <= SUPPORT_MAX_HEIGHT:
        return "chair" if along < CHAIR_MAX_ALONG_THIGH else "thighs"
    return "crossed" if chest <= CROSSED_MAX_CHEST else "free"


def classify(measured):
    """(arm_position, support_type) from measure_wrists output.

    Support needs every observed wrist low: with crossed arms a single low
    wrist is usually a tracking slip, so one-handed pushing is not detected.
    """
    sides = [s for s in (_side_position(measured, side) for side in SIDES) if s is not None]
    if not sides:
        return None, None
    support = [s for s in sides if s in SUPPORT_TYPES]
    if support and len(support) == len(sides):
        return "hands_support", "thighs" if "thighs" in support else "chair"
    upper = [s for s in sides if s not in SUPPORT_TYPES]
    return ("crossed" if all(s == "crossed" for s in upper) else "free"), None


def compute_arm_position(frames, exercise_id="sit_to_stand"):
    """Measurements plus the rule's decision for one rep's frames; null for other exercises."""
    measured = measure_wrists(frames) if exercise_id in EXERCISES else dict.fromkeys(MEASUREMENTS)
    position, support = classify(measured)
    return {**measured, "arm_position": position, "arm_support_type": support,
            "arm_position_version": VERSION}
