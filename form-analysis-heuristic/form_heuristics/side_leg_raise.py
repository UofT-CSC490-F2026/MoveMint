"""Dimensionless, calibrated checks for standing side-leg abduction.

Movement guidance: https://www.nhs.uk/live-well/exercise/strength-exercises/
The numerical tolerances below are prototype settings, not clinical cutoffs.
Pure geometry only: this module has no model, NumPy or network dependency.
"""

from dataclasses import dataclass
from math import atan2, degrees, isfinite, hypot
from statistics import median

from .sit_to_stand import angle, dot, norm, percentile, points, sub, torso, unit


LEGS = {"left": (23, 25, 27, 24), "right": (24, 26, 28, 23)}


@dataclass(frozen=True)
class Tolerances:
    minimum_abduction_deg: float = 20.
    abduction_scale_deg: float = 20.
    knee_grace_deg: float = 5.
    knee_scale_deg: float = 20.
    forward_grace_deg: float = 15.
    forward_scale_deg: float = 30.
    backward_grace_deg: float = 15.
    backward_scale_deg: float = 30.
    hip_hike_grace_ratio: float = .03
    hip_hike_scale_ratio: float = .10
    trunk_lean_grace_deg: float = 5.
    trunk_lean_scale_deg: float = 15.
    top_band_deg: float = 10.
    minimum_motion_deg: float = 3.
    minimum_axis_alignment: float = .85

    def __post_init__(self):
        if any(not isfinite(v) or v < 0 for v in vars(self).values()):
            raise ValueError("Side-leg tolerances must be finite and nonnegative")
        if min(self.abduction_scale_deg, self.knee_scale_deg, self.forward_scale_deg,
               self.backward_scale_deg, self.hip_hike_scale_ratio, self.trunk_lean_scale_deg, self.top_band_deg) <= 0:
            raise ValueError("Score scales and top band must be positive")
        if not 0 < self.minimum_axis_alignment <= 1:
            raise ValueError("Axis alignment must be in (0, 1]")


DEFAULT_TOLERANCES = Tolerances()
RESPONSES = {
    "too_low": ("If comfortable, lift your leg a little farther to the side.",
                "Try a slightly larger sideways lift, within your comfortable range.",
                "If comfortable, move your raised leg a little farther sideways."),
    "knee_bent": ("Try keeping your raised leg a little straighter.",
                  "If comfortable, straighten the knee of your raised leg a little.",
                  "Keep a little less bend in your raised knee."),
    "knee_back": ("Try keeping your raised knee from moving behind your hip.",
                  "Bring your raised leg a little more to the side, if comfortable.",
                  "Keep the sideways lift from drifting backward."),
    "leg_forward": ("Try moving your leg sideways rather than forward.",
                    "Keep the lift out to your side.",
                    "If comfortable, bring your leg more to the side as you lift."),
    "hip_hike": ("Try keeping your hips level as you lift your leg.",
                 "Lift your leg without lifting that side of your pelvis as much.",
                 "If comfortable, keep both sides of your hips more level."),
    "trunk_lean": ("Try keeping your upper body more upright.",
                   "Keep your chest centered as you lift your leg.",
                   "If comfortable, lean a little less to the side."),
}


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _lateral(p, vertical):
    hips = sub(p[24], p[23])  # anatomical left hip towards right hip
    return unit(tuple(v - dot(hips, vertical) * up for v, up in zip(hips, vertical)))


def _knees(p):
    return {side: angle(sub(p[hip], p[knee]), sub(p[ankle], p[knee]))
            for side, (hip, knee, ankle, _) in LEGS.items()}


def _smooth(values):
    return [median(values[max(0, i - 1):i + 2]) for i in range(len(values))]


def _lift(p, side, vertical, lateral):
    hip, knee, _, _ = LEGS[side]
    thigh = sub(p[knee], p[hip])
    outward = dot(thigh, lateral) * (1 if side == "right" else -1)
    return degrees(atan2(outward, -dot(thigh, vertical)))


def measure(frames, calibration, camera_view=None, *, tolerances=DEFAULT_TOLERANCES, score_limit=1.):
    """Return nonnegative deviations, or None when tracking/calibration is insufficient.

    The standing calibration supplies upright, body axes, habitual knee extension
    and neutral leg/hip positions. Frontal checks require front/oblique views;
    forward deviation requires side/oblique views. Turning away from calibration
    omits orientation-sensitive scores instead of asserting that they passed.
    """
    reference = []
    for frame in calibration:
        p = points(frame)
        if p is None:
            continue
        try:
            reference.append((p, _knees(p)))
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
        if torso_length < 1e-8:
            return None
    except ValueError:
        return None
    neutral = {side: median(_lift(p, side, vertical, lateral) for p, _ in reference) for side in LEGS}
    try:
        neutral_thigh = {side: unit(tuple(median(sub(p[knee], p[hip])[i] for p, _ in reference) for i in range(3)))
                         for side, (hip, knee, _, _) in LEGS.items()}
    except ValueError:
        return None
    knee_targets = {side: min(175., median(knees[side] for _, knees in reference)) for side in LEGS}
    hip_rest = {side: median(dot(sub(p[hip], p[other]), vertical) for p, _ in reference)
                for side, (hip, _, _, other) in LEGS.items()}
    samples = []
    for frame in frames:
        p = points(frame)
        if p is None:
            continue
        try:
            samples.append({"p": p, "knees": _knees(p),
                            "aligned": dot(_lateral(p, vertical), lateral) >= tolerances.minimum_axis_alignment,
                            "excursions": {side: angle(sub(p[knee], p[hip]), neutral_thigh[side])
                                           for side, (hip, knee, _, _) in LEGS.items()},
                            "lifts": {side: _lift(p, side, vertical, lateral) for side in LEGS}})
        except ValueError:
            continue
    if len(samples) < 8 or len(samples) < .8 * len(frames):
        return None
    # Use input order as the rep clock, matching the canonical ordered frame payload.
    lifts = {side: _smooth([s["lifts"][side] for s in samples]) for side in LEGS}
    excursions = {side: _smooth([s["excursions"][side] for s in samples]) for side in LEGS}
    motion = {side: percentile(values, .9) - percentile(values, .1) for side, values in excursions.items()}
    side = max(motion, key=motion.get)
    other_side = "left" if side == "right" else "right"
    aligned = [i for i, s in enumerate(samples) if s["aligned"]]
    frontal = camera_view in ("front", "oblique") and len(aligned) >= .8 * len(samples)
    depth = camera_view in ("side", "oblique") and len(aligned) >= .8 * len(samples)
    if motion[side] < tolerances.minimum_motion_deg:
        # A still body has no identifiable moving leg. Do not invent limb-specific cues.
        values = {"too_low": tolerances.minimum_abduction_deg / tolerances.abduction_scale_deg} if frontal else None
    elif motion[other_side] >= .8 * motion[side]:
        return None  # both legs moving similarly: cannot identify a single-leg repetition
    else:
        hip, knee, _, other = LEGS[side]
        top_level = percentile(excursions[side], .9)
        top = [i for i, value in enumerate(excursions[side]) if value >= top_level - tolerances.top_band_deg]
        knee_angles = _smooth([s["knees"][side] for s in samples])
        values = {"knee_bent": max(0., knee_targets[side] - tolerances.knee_grace_deg -
                                    percentile([knee_angles[i] for i in top], .25)) / tolerances.knee_scale_deg}
        visible_top = [i for i in top if samples[i]["aligned"]]
        if frontal and len(visible_top) >= .8 * len(top):
            peak = percentile([lifts[side][i] for i in visible_top], .9) - neutral[side]
            hikes = [(dot(sub(samples[i]["p"][hip], samples[i]["p"][other]), vertical) - hip_rest[side]) / torso_length
                     for i in visible_top]
            leans = [abs(degrees(atan2(dot(torso(samples[i]["p"]), lateral), dot(torso(samples[i]["p"]), vertical))))
                     for i in visible_top]
            values.update(too_low=max(0., tolerances.minimum_abduction_deg - peak) / tolerances.abduction_scale_deg,
                          hip_hike=max(0., percentile(hikes, .9) - tolerances.hip_hike_grace_ratio) / tolerances.hip_hike_scale_ratio,
                          trunk_lean=max(0., percentile(leans, .9) - tolerances.trunk_lean_grace_deg) / tolerances.trunk_lean_scale_deg)
        if depth and len(visible_top) >= .8 * len(top):
            planes = []
            for i in visible_top:
                thigh = sub(samples[i]["p"][knee], samples[i]["p"][hip])
                across = dot(thigh, lateral) * (1 if side == "right" else -1)
                ahead = dot(thigh, forward)
                if hypot(across, ahead) >= .1 * norm(thigh):
                    planes.append(degrees(atan2(ahead, across)))
            if len(planes) >= .8 * len(visible_top):
                values["leg_forward"] = max(0., percentile(planes, .75) - tolerances.forward_grace_deg) / tolerances.forward_scale_deg
                values["knee_back"] = max(0., -percentile(planes, .25) - tolerances.backward_grace_deg) / tolerances.backward_scale_deg
    if values is None:
        return None
    # Resolve equal saturated scores towards alignment before asking for more range.
    order = ("leg_forward", "knee_back", "knee_bent", "hip_hike", "trunk_lean", "too_low")
    return {key: round(min(score_limit, values[key]) if score_limit is not None else values[key], 6)
            for key in order if key in values}
