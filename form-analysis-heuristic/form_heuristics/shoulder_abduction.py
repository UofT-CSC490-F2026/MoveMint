"""Calibrated, dimensionless checks for single-arm shoulder abduction.

Numerical tolerances are prototype settings, not clinical cutoffs. Uses only
MediaPipe world geometry; no model, NumPy or network dependency.
"""

from dataclasses import dataclass
from math import atan2, degrees, hypot, isfinite
from statistics import median

from .side_leg_raise import _cross, _lateral, _smooth
from .sit_to_stand import angle, dot, norm, percentile, points, sub, torso, unit

JOINTS = (11, 12, 13, 14, 15, 16, 23, 24)
ARMS = {"left": (11, 13, 15, 12), "right": (12, 14, 16, 11)}


@dataclass(frozen=True)
class Tolerances:
    minimum_abduction_deg: float = 80.
    abduction_scale_deg: float = 30.
    elbow_grace_deg: float = 5.
    elbow_scale_deg: float = 20.
    plane_grace_deg: float = 15.
    plane_scale_deg: float = 30.
    shoulder_hike_grace_ratio: float = .03
    shoulder_hike_scale_ratio: float = .25
    trunk_lean_grace_deg: float = 5.
    trunk_lean_scale_deg: float = 15.
    top_band_deg: float = 20.
    minimum_motion_deg: float = 3.
    minimum_axis_alignment: float = .85

    def __post_init__(self):
        if any(not isfinite(v) or v < 0 for v in vars(self).values()):
            raise ValueError("Arm tolerances must be finite and nonnegative")
        if min(self.abduction_scale_deg, self.elbow_scale_deg, self.plane_scale_deg,
               self.shoulder_hike_scale_ratio, self.trunk_lean_scale_deg, self.top_band_deg) <= 0:
            raise ValueError("Score scales and top band must be positive")
        if not 0 < self.minimum_axis_alignment <= 1:
            raise ValueError("Axis alignment must be in (0, 1]")


DEFAULT_TOLERANCES = Tolerances()
RESPONSES = {
    "too_low": ("If comfortable, lift your arm a little farther to the side.",
                "Try a slightly larger sideways arm lift within your comfortable range.",
                "Raise your arm a little higher to the side, if comfortable."),
    "elbow_bent": ("Try keeping your raised arm a little straighter.",
                   "If comfortable, straighten your raised elbow a little.",
                   "Keep a little less bend in your raised elbow."),
    "arm_plane": ("Keep your arm lifting out to your side.",
                  "Try moving your arm sideways rather than forward or back.",
                  "If comfortable, bring your raised arm more to the side."),
    "shoulder_hike": ("Try keeping your raised shoulder relaxed.",
                      "Lift your arm with a little less shrugging.",
                      "If comfortable, keep your shoulder from rising toward your ear."),
    "trunk_lean": ("Try keeping your upper body more upright.",
                   "Keep your chest centered as you lift your arm.",
                   "If comfortable, lean a little less to the side."),
}


def _elbows(p):
    return {s: angle(sub(p[h], p[e]), sub(p[w], p[e])) for s, (h, e, w, _) in ARMS.items()}


def measure(frames, calibration, camera_view=None, *, tolerances=DEFAULT_TOLERANCES, score_limit=1., signed=False):
    """Measure a completed single-arm rep; omit checks unsupported by the view.

    signed=True keeps negative values (better than the tolerance), so subtracting the mean of
    three reference reps compares a rep with that person's own range: a rep 25 degrees lower than
    the references scores about .8 too_low even when both are far above minimum_abduction_deg.
    """
    reference = []
    for frame in calibration:
        p = points(frame, JOINTS)
        if p is not None:
            try:
                reference.append((p, _elbows(p)))
            except ValueError:
                continue
    if len(reference) < 5:
        return None
    try:
        vertical = unit(tuple(median(torso(p)[i] for p, _ in reference) for i in range(3)))
        hip_line = tuple(median(sub(p[24], p[23])[i] for p, _ in reference) for i in range(3))
        lateral = unit(tuple(v - dot(hip_line, vertical) * up for v, up in zip(hip_line, vertical)))
        forward = unit(_cross(vertical, lateral))
        torso_length = median(norm(torso(p)) for p, _ in reference)
        neutral = {s: unit(tuple(median(sub(p[e], p[h])[i] for p, _ in reference) for i in range(3)))
                   for s, (h, e, _, _) in ARMS.items()}
    except ValueError:
        return None
    if torso_length < 1e-8:
        return None
    targets = {s: min(175., median(elbows[s] for _, elbows in reference)) for s in ARMS}
    shoulder_rest = {s: median(dot(sub(p[h], p[o]), vertical) for p, _ in reference)
                     for s, (h, _, _, o) in ARMS.items()}
    samples = []
    for frame in frames:
        p = points(frame, JOINTS)
        if p is not None:
            try:
                samples.append({"p": p, "elbows": _elbows(p),
                                "aligned": dot(_lateral(p, vertical), lateral) >= tolerances.minimum_axis_alignment,
                                "excursion": {s: angle(sub(p[e], p[h]), neutral[s])
                                              for s, (h, e, _, _) in ARMS.items()}})
            except ValueError:
                continue
    if len(samples) < 8 or len(samples) < .8 * len(frames):
        return None
    excursions = {s: _smooth([f["excursion"][s] for f in samples]) for s in ARMS}
    motion = {s: percentile(v, .9) - percentile(v, .1) for s, v in excursions.items()}
    side = max(motion, key=motion.get)
    frontal = camera_view in ("front", "oblique") and sum(s["aligned"] for s in samples) >= .8 * len(samples)
    depth = camera_view in ("side", "oblique") and sum(s["aligned"] for s in samples) >= .8 * len(samples)
    if motion[side] < tolerances.minimum_motion_deg:
        values = {"too_low": tolerances.minimum_abduction_deg / tolerances.abduction_scale_deg} if frontal else None
    elif min(motion.values()) >= .8 * motion[side]:
        return None  # Bilateral movement is outside this single-arm exercise.
    else:
        h, e, _, other = ARMS[side]
        top_level = percentile(excursions[side], .9)
        top = [i for i, value in enumerate(excursions[side]) if value >= top_level - tolerances.top_band_deg]
        elbows = _smooth([s["elbows"][side] for s in samples])
        values = {"elbow_bent": (targets[side] - tolerances.elbow_grace_deg -
                                     percentile([elbows[i] for i in top], .25)) / tolerances.elbow_scale_deg}
        visible = [i for i in top if samples[i]["aligned"]]
        if len(visible) >= .8 * len(top):
            sign = 1 if side == "right" else -1
            arms = [sub(samples[i]["p"][e], samples[i]["p"][h]) for i in visible]
            if frontal:
                lifts = [degrees(atan2(sign * dot(a, lateral), -dot(a, vertical))) for a in arms]
                rest = degrees(atan2(sign * dot(neutral[side], lateral), -dot(neutral[side], vertical)))
                hikes = [(dot(sub(samples[i]["p"][h], samples[i]["p"][other]), vertical) - shoulder_rest[side]) / torso_length for i in visible]
                leans = [abs(degrees(atan2(dot(torso(samples[i]["p"]), lateral), dot(torso(samples[i]["p"]), vertical)))) for i in visible]
                values.update(too_low=(tolerances.minimum_abduction_deg - (percentile(lifts, .9) - rest)) / tolerances.abduction_scale_deg,
                              shoulder_hike=(percentile(hikes, .9) - tolerances.shoulder_hike_grace_ratio) / tolerances.shoulder_hike_scale_ratio,
                              trunk_lean=(percentile(leans, .9) - tolerances.trunk_lean_grace_deg) / tolerances.trunk_lean_scale_deg)
            if depth:
                planes = [degrees(atan2(abs(dot(a, forward)), sign * dot(a, lateral))) for a in arms
                          if hypot(dot(a, lateral), dot(a, forward)) >= .1 * norm(a)]
                if len(planes) >= .8 * len(visible):
                    values["arm_plane"] = (percentile(planes, .75) - tolerances.plane_grace_deg) / tolerances.plane_scale_deg
    if values is None:
        return None
    order = ("arm_plane", "elbow_bent", "shoulder_hike", "trunk_lean", "too_low")
    if not signed:
        values = {k: max(0., v) for k, v in values.items()}
    return {k: round(min(score_limit, values[k]) if score_limit is not None else values[k], 6)
            for k in order if k in values}
