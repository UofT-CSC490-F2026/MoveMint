"""Arrow schemas for the gold tables in a2/diagrams/gold_schema.dbml.

DBML enums (SplitRole, EvalRole) are stored as strings and checked in
gold_validation.py. GoldRepSequence is out of scope for gold v1.
"""

import pyarrow as pa


GOLD_SCHEMA_VERSION = "1"
FEATURE_SET_VERSION = "fs_v1"
BASELINE_VERSION = "bl_v1"
BASELINE_METHOD = "first_n_reps"
SPLIT_VERSION = "split_v1"
_SCHEMA_METADATA = {b"gold_schema_version": GOLD_SCHEMA_VERSION.encode("utf-8")}

# Old silver v2 files used a hyphenated spelling; v3 adapters write sit_to_stand.
EXERCISE_ALIASES = {"sit-to-stand": "sit_to_stand", "sit_to_stand": "sit_to_stand"}

SPLIT_ROLES = frozenset({"train_pool", "test"})
EVAL_ROLES = frozenset({"cv_validation", "test"})
EXCLUSION_REASONS = frozenset({"too_short", "low_detection_rate", "missing_joint"})
SIGNAL_LEGS = frozenset({"both", "left", "right"})
START_POSTURES = frozenset({"seated", "standing"})
SYNTHETIC_MISTAKES = frozenset({"too_shallow", "too_fast", "trunk_lean", "asymmetry"})


def _float(name):
    return pa.field(name, pa.float32(), nullable=True)


REP_FEATURES_SCHEMA = pa.schema(
    [
        pa.field("recording_id", pa.string(), nullable=False),
        pa.field("rep_index", pa.int32(), nullable=False),
        pa.field("exercise_id", pa.string(), nullable=False),
        pa.field("participant_id", pa.string(), nullable=False),
        pa.field("source_dataset", pa.string(), nullable=False),
        pa.field("sensor", pa.string(), nullable=False),
        pa.field("camera_view", pa.string(), nullable=True),
        pa.field("label_correct", pa.bool_(), nullable=False),
        pa.field("label_source", pa.string(), nullable=False),
        pa.field("label_reviewed", pa.bool_(), nullable=True),
        pa.field("rep_duration_ms", pa.int64(), nullable=False),
        pa.field("start_posture", pa.string(), nullable=True),
        pa.field("rise_duration_ms", pa.int64(), nullable=True),
        _float("rise_frac"),
        pa.field("signal_leg", pa.string(), nullable=False),
        _float("knee_angle_min_deg"),
        _float("knee_angle_max_deg"),
        _float("knee_rom_deg"),
        _float("knee_peak_velocity_dps"),
        _float("knee_peak_velocity_norm"),
        _float("hip_angle_min_deg"),
        _float("hip_angle_max_deg"),
        _float("hip_rom_deg"),
        _float("trunk_lean_max_deg"),
        _float("pelvis_rise_m"),
        _float("knee_asymmetry_mean_deg"),
        _float("knee_asymmetry_max_deg"),
        _float("jerk_norm"),
        _float("knee_rom_ratio_to_baseline"),
        _float("rep_duration_ratio_to_baseline"),
        _float("knee_rom_pct_of_person_max"),
        _float("trunk_lean_delta_deg"),
        _float("knee_asymmetry_delta_deg"),
        pa.field("n_frames", pa.int32(), nullable=False),
        pa.field("detection_rate", pa.float32(), nullable=False),
        pa.field("is_usable", pa.bool_(), nullable=False),
        pa.field("exclusion_reason", pa.string(), nullable=True),
        pa.field("was_resampled", pa.bool_(), nullable=False),
        pa.field("feature_set_version", pa.string(), nullable=False),
        pa.field("pose_model_version", pa.string(), nullable=False),
        pa.field("gold_run_id", pa.string(), nullable=False),
    ],
    metadata=_SCHEMA_METADATA,
)

# Training-only augmented reps (Phase 2 Step 12): the GoldRepFeatures columns plus provenance.
# recording_id is a synthetic ID; never mixed into rep_features or any evaluation table.
SYNTHETIC_REP_SCHEMA = pa.schema(
    [
        pa.field("synthetic_id", pa.string(), nullable=False),
        pa.field("source_recording_id", pa.string(), nullable=False),
        pa.field("source_rep_index", pa.int32(), nullable=False),
        pa.field("synthetic_mistake", pa.string(), nullable=False),
        pa.field("magnitude", pa.float32(), nullable=False),
        pa.field("seed", pa.int32(), nullable=False),
        *[field for field in REP_FEATURES_SCHEMA if field.name not in ("recording_id", "rep_index")],
    ],
    metadata=_SCHEMA_METADATA,
)

REP_BASELINE_SCHEMA = pa.schema(
    [
        pa.field("participant_id", pa.string(), nullable=False),
        pa.field("exercise_id", pa.string(), nullable=False),
        pa.field("baseline_version", pa.string(), nullable=False),
        pa.field("baseline_method", pa.string(), nullable=False),
        pa.field("n_reps_used", pa.int32(), nullable=False),
        _float("knee_rom_ref_deg"),
        _float("knee_rom_max_ref_deg"),
        _float("hip_rom_ref_deg"),
        _float("trunk_lean_ref_deg"),
        _float("knee_asymmetry_ref_deg"),
        pa.field("rep_duration_ref_ms", pa.int64(), nullable=True),
    ],
    metadata=_SCHEMA_METADATA,
)

PARTICIPANT_SPLIT_SCHEMA = pa.schema(
    [
        pa.field("participant_id", pa.string(), nullable=False),
        pa.field("source_dataset", pa.string(), nullable=False),
        pa.field("split_version", pa.string(), nullable=False),
        pa.field("split_role", pa.string(), nullable=False),
        pa.field("cv_fold", pa.int16(), nullable=True),
        pa.field("seed", pa.int32(), nullable=False),
        pa.field("created_at", pa.timestamp("us", tz="UTC"), nullable=False),
    ],
    metadata=_SCHEMA_METADATA,
)

REP_PREDICTION_SCHEMA = pa.schema(
    [
        pa.field("run_id", pa.string(), nullable=False),
        pa.field("recording_id", pa.string(), nullable=False),
        pa.field("rep_index", pa.int32(), nullable=False),
        pa.field("participant_id", pa.string(), nullable=False),
        pa.field("eval_role", pa.string(), nullable=False),
        pa.field("cv_fold", pa.int16(), nullable=True),
        pa.field("model_name", pa.string(), nullable=False),
        pa.field("predicted_proba_correct", pa.float32(), nullable=False),
        pa.field("predicted_correct", pa.bool_(), nullable=False),
        pa.field("threshold", pa.float32(), nullable=False),
        pa.field("feature_set_version", pa.string(), nullable=False),
        pa.field("split_version", pa.string(), nullable=False),
        pa.field("gold_run_id", pa.string(), nullable=False),
    ],
    metadata=_SCHEMA_METADATA,
)
