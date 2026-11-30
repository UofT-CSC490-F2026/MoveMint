"""Rep-level, dimensionless MediaPipe sit-to-stand checks.

Movement guidance (numerical score thresholds below are prototype tuning values):
https://www.nhs.uk/live-well/exercise/strength-exercises/
https://www.nari.net.au/FAQs/qr-sit-to-stand
https://www.cdc.gov/steadi/media/pdfs/STEADI-Assessment-30Sec-508.pdf

Knee flexion cannot establish chair contact or locate the seat. Stance guidance
varies from hip to shoulder width; shoulder width is this application's target.
"""

from dataclasses import dataclass
from math import acos, atan2, degrees, isfinite, sqrt
from statistics import median

JOINTS = (11, 12, 23, 24, 25, 26, 27, 28)
FOOT_JOINTS = (29, 30, 31, 32)


@dataclass(frozen=True)
class Tolerances:
    """Measurement deadbands/scales; engine score thresholds still apply afterward."""

    minimum_seated_knee_deg: float = 90.
    maximum_seated_knee_deg: float = 110.
    depth_scale_deg: float = 20.
    extension_grace_deg: float = 5.
    extension_scale_deg: float = 20.
    standing_window_ms: float = 200.
    standing_lean_deg: float = 15.
    stance_min_ratio: float = .9
    stance_max_ratio: float = 1.1
    stance_scale_ratio: float = .3
    knee_inward_ratio: float = .10
    lateral_lean_deg: float = 5.
    heel_lift_ratio: float = .15
    minimum_descent_middle_s: float = .45

    def __post_init__(self):
        if any(not isfinite(value) or value < 0 for value in vars(self).values()):
            raise ValueError("Sit-to-stand tolerances must be finite and nonnegative")
        if min(self.depth_scale_deg, self.extension_scale_deg, self.standing_window_ms, self.stance_scale_ratio) <= 0:
            raise ValueError("Score scales and standing window must be positive")
        if self.stance_min_ratio >= self.stance_max_ratio or self.minimum_seated_knee_deg >= self.maximum_seated_knee_deg:
            raise ValueError("Minimum tolerances must be below their maximums")


DEFAULT_TOLERANCES = Tolerances()

RESPONSES = {
    "extension": ("Try standing a little taller.", "Stand up a little straighter.", "If comfortable, straighten a little more as you stand."),
    "depth": ("Lower a little more toward the chair.", "Try sitting back a little farther.", "If comfortable, go a little lower as you sit."),
    "trunk_lean": ("Keep your chest up as you finish standing.", "Try leaning forward less when standing tall.", "If comfortable, stand with your chest a little more upright."),
    "asymmetry": ("Try moving both legs together.", "Keep the movement even on both sides.", "If comfortable, straighten both legs together."),
    "excessive_depth": ("Try bending your knees a little less as you sit.", "Try not to bend so low as you sit.", "If comfortable, use a smaller bend as you sit."),
    "feet_too_narrow": ("Move your feet a little farther apart.", "Try a little more space between your feet.", "If comfortable, move your feet closer to shoulder width."),
    "feet_too_wide": ("Bring your feet a little closer together.", "Try a little less space between your feet.", "If comfortable, bring your feet closer to shoulder width."),
    "knee_valgus": ("Keep your knees in line with your feet.", "Try not to let your knees fall inward.", "If comfortable, keep your knees from moving inward."),
    "lateral_lean": ("Keep your chest centered over your feet.", "Try leaning less to the side.", "If comfortable, keep your shoulders level."),
    "heel_lift": ("Keep your heels on the floor.", "Try keeping your feet flat.", "If comfortable, keep your heels down as you move."),
    "fast_descent": ("Sit down a little more slowly.", "Take a little more time as you sit.", "If comfortable, lower yourself more slowly."),
}


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def norm(v):
    return sqrt(sum(x * x for x in v))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def unit(v):
    size = norm(v)
    if size < 1e-8:
        raise ValueError("Degenerate body axis")
    return tuple(x / size for x in v)


def angle(u, v):
    size = norm(u) * norm(v)
    if size < 1e-8:
        raise ValueError("Degenerate limb")
    return degrees(acos(max(-1., min(1., sum(x * y for x, y in zip(u, v)) / size))))


def percentile(values, q):
    values = sorted(values)
    index = (len(values) - 1) * q
    lower = int(index)
    return values[lower] + (values[min(lower + 1, len(values) - 1)] - values[lower]) * (index - lower)


def _point(row):
    if not row or len(row) < 3 or any(v is None or not isfinite(v) for v in row[:3]):
        return None
    if any(v is not None and (not isfinite(v) or v < .5) for v in row[3:5]):
        return None
    return row[:3]


def points(frame, joints=JOINTS):
    world = frame.get("world")
    if frame.get("n_poses") != 1 or not world or len(world) != 33:
        return None
    result = {}
    for joint in joints:
        point = _point(world[joint])
        if point is None:
            return None
        result[joint] = point
    for joint in FOOT_JOINTS:
        point = _point(world[joint])
        if point is not None:
            result[joint] = point
    return result


def torso(p):
    return tuple((p[11][i] + p[12][i] - p[23][i] - p[24][i]) / 2 for i in range(3))


def _angles(p):
    return (
        angle(sub(p[23], p[25]), sub(p[27], p[25])),
        angle(sub(p[24], p[26]), sub(p[28], p[26])),
        angle(sub(p[11], p[23]), sub(p[25], p[23])),
        angle(sub(p[12], p[24]), sub(p[26], p[24])),
    )


def _descent_seconds(samples):
    """Time through the middle 60% of a downward knee-angle excursion.

    Interpolate threshold crossings so this is not tied to frame rate. Slow
    ascent does not hide a fast descent, and timestamps remain on the rep clock.
    """
    if any(s["t"] is None for s in samples):
        return None
    knees = [s["knee"] for s in samples]
    low, high = percentile(knees, .1), percentile(knees, .9)
    if high - low < 30:
        return None
    upper, lower = low + .8 * (high - low), low + .2 * (high - low)
    started, durations = None, []
    for a, b in zip(samples, samples[1:]):
        if b["t"] <= a["t"]:
            continue
        ka, kb = a["knee"], b["knee"]
        if kb >= upper:
            started = None
        if ka >= upper > kb:
            started = a["t"] + (ka - upper) / (ka - kb) * (b["t"] - a["t"])
        if started is not None and ka > lower >= kb:
            end = a["t"] + (ka - lower) / (ka - kb) * (b["t"] - a["t"])
            durations.append((end - started) / 1000)
            started = None
    return min(durations) if durations else None


def _heel_pitch(p, heel, toe, vertical):
    if heel not in p or toe not in p:
        return None
    foot = sub(p[heel], p[toe])
    length = norm(foot)
    return dot(foot, vertical) / length if length > 1e-6 else None


def measure(frames, calibration, camera_view=None, *, tolerances=DEFAULT_TOLERANCES, score_limit=1.):
    """Angles remove body scale and individual limb-length effects.

    Normalize each limb independently through vector lengths, rather than using
    pixel height or assuming equal femur/tibia proportions. Standing calibration
    supplies the person's upright direction, including camera pitch and roll.
    """
    reference = []
    for frame in calibration:
        p = points(frame)
        if p is not None:
            try:
                reference.append((p, _angles(p)))
            except ValueError:
                pass
    if len(reference) < 5:
        return None
    try:
        vertical = unit(tuple(median(torso(p)[i] for p, _ in reference) for i in range(3)))
        shoulders = tuple(median(sub(p[11], p[12])[i] for p, _ in reference) for i in range(3))
        lateral = unit(tuple(shoulders[i] - dot(shoulders, vertical) * vertical[i] for i in range(3)))
        shoulder_width = median(norm(sub(p[11], p[12])) for p, _ in reference)
    except ValueError:
        return None
    targets = [min(175., median(a[i] for _, a in reference)) for i in range(4)]
    inward_reference = [median(dot(sub(p[27], p[25]), lateral) for p, _ in reference),
                        median(dot(sub(p[26], p[28]), lateral) for p, _ in reference)]
    samples = []
    for frame in frames:
        p = points(frame)
        if p is None:
            continue
        try:
            angles = _angles(p)
            t = frame.get("t_ms")
            samples.append({"p": p, "angles": angles, "knee": (angles[0] + angles[1]) / 2,
                            "lean": angle(torso(p), vertical),
                            "t": t if isinstance(t, (int, float)) and isfinite(t) else None})
        except ValueError:
            continue
    # Require coverage of the entire rep, not just a few visible samples.
    if len(samples) < 8 or len(samples) < .8 * len(frames):
        return None
    if all(s["t"] is not None for s in samples):
        samples.sort(key=lambda s: s["t"])
    knees = [s["knee"] for s in samples]
    # A standing-start cycle must return to standing. Its initial upright hold
    # must never satisfy the extension check for a bent finish. Seated-start
    # cycles use the middle standing phase instead.
    edge_count = max(1, min(3, len(samples) // 5))
    starts_standing = median(knees[:edge_count]) >= (median(targets[:2]) + 90) / 2
    if starts_standing:
        if all(s["t"] is not None for s in samples):
            top = [s for s in samples if s["t"] >= samples[-1]["t"] - tolerances.standing_window_ms]
        else:
            top = samples[-max(3, len(samples) // 10):]
    else:
        # Median smoothing prevents an isolated straight-knee tracking spike
        # from defining the standing phase of a seated-start cycle.
        smooth = [median(knees[max(0, i - 1):i + 2]) for i in range(len(samples))]
        cutoff = percentile(smooth, .9)
        top = [s for i, s in enumerate(samples) if smooth[i] >= cutoff]
    extension = max(max(0., target - tolerances.extension_grace_deg -
                        percentile([s["angles"][i] for s in top], .75))
                    for i, target in enumerate(targets)) / tolerances.extension_scale_deg
    values = {
        "extension": extension,
        "depth": max(0., percentile(knees, .1) - tolerances.maximum_seated_knee_deg) / 35,
        "excessive_depth": max(0., tolerances.minimum_seated_knee_deg - percentile(knees, .1)) / tolerances.depth_scale_deg,
        # Forward lean during the transition is normal; check upright posture
        # at standing, rather than cueing against the nose-over-toes movement.
        "trunk_lean": max(0., percentile([s["lean"] for s in top], .25) - tolerances.standing_lean_deg) / 25,
    }
    # Bilateral comparisons are unreliable when the far leg is hidden in side view.
    if camera_view == "front":
        values["asymmetry"] = max(0., percentile([abs(s["angles"][0] - s["angles"][1]) for s in samples], .9) - 10) / 25
        # Skip frontal-plane checks if the person turns substantially away from
        # their calibrated orientation. Depth separation is not stance width.
        frontal = [s for s in samples if norm(sub(s["p"][11], s["p"][12])) > 1e-8
                   and dot(unit(sub(s["p"][11], s["p"][12])), lateral) >= .85]
        if len(frontal) >= .8 * len(samples):
            widths = [abs(dot(sub(s["p"][27], s["p"][28]), lateral)) / shoulder_width for s in frontal]
            width = median(widths)
            values["feet_too_narrow"] = max(0., tolerances.stance_min_ratio - width) / tolerances.stance_scale_ratio
            values["feet_too_wide"] = max(0., width - tolerances.stance_max_ratio) / tolerances.stance_scale_ratio
            inward, side_lean = [], []
            for s in frontal:
                p = s["p"]
                inward.append(max(dot(sub(p[27], p[25]), lateral) - inward_reference[0],
                                  dot(sub(p[26], p[28]), lateral) - inward_reference[1]) / shoulder_width)
                side_lean.append(degrees(atan2(abs(dot(torso(p), lateral)), max(1e-8, dot(torso(p), vertical)))))
            values["knee_valgus"] = max(0., percentile(inward, .9) - tolerances.knee_inward_ratio) / .35
            values["lateral_lean"] = max(0., percentile(side_lean, .9) - tolerances.lateral_lean_deg) / 15
    # Heel/toe landmarks are optional and can be foreshortened in frontal view.
    # Require confident side-view geometry; missing feet never imply flat feet.
    if camera_view == "side":
        heel_scores = []
        for heel, toe in ((29, 31), (30, 32)):
            baseline = [v for p, _ in reference if (v := _heel_pitch(p, heel, toe, vertical)) is not None]
            observed = [v for s in samples if (v := _heel_pitch(s["p"], heel, toe, vertical)) is not None]
            if len(baseline) >= 5 and len(observed) >= .8 * len(samples):
                heel_scores.append(percentile(observed, .9) - median(baseline))
        if heel_scores:
            values["heel_lift"] = max(0., max(heel_scores) - tolerances.heel_lift_ratio) / .3
    descent = _descent_seconds(samples)
    if descent is not None:
        values["fast_descent"] = max(0., tolerances.minimum_descent_middle_s - descent) / .35
    return {key: round(min(score_limit, value) if score_limit is not None else value, 6)
            for key, value in values.items()}
