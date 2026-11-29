"""Prototype measurement allowances, expressed in each canonical feature's units.

These are engineering defaults for broad deviation checks, not estimates from
three reference reps or validated clinical thresholds. Keep percentage points
distinct from ratios, and normalized lengths distinct from degrees.
"""

from data_pipeline.shared.movement_features import SPECS


UNIT_NOISE_FLOORS = {"deg": 5., "fraction": .1, "count": 1.,
                     "dimensionless": .25, "body lengths": .05,
                     "hip widths": .15, "leg lengths": .1,
                     "foot lengths": .1, "torso lengths": .15,
                     "thigh lengths": .15}

DEFAULT_NOISE_FLOORS = {
    "knee_rom_ratio_to_baseline": .1,
    "rep_duration_ratio_to_baseline": .15,
    "knee_peak_velocity_norm": .25,
    "knee_rom_pct_of_person_max": 10.,  # percentage points, not a 0-1 ratio
    "trunk_lean_delta_deg": 5.,
    "knee_asymmetry_delta_deg": 5.,
    **{name: UNIT_NOISE_FLOORS[unit] for name, (_, unit, _) in SPECS.items()},
    "pelvis_jerk_norm": 1.,
    "stance_width_shift": .15,
    "arm_position_shift": .15,
}

DEFAULT_GATE_FEATURES = tuple(DEFAULT_NOISE_FLOORS)
