"""Arrow schemas for the gold tables in data_pipeline/diagrams/gold_schema.dbml.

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
EXERCISE_ALIASES = {"sit-to-stand": "sit_to_stand", "sit_to_stand": "sit_to_stand",
                    "shoulder_abduction": "shoulder_abduction", "arm_abduction": "shoulder_abduction",
                    "side_leg_raise": "side_leg_raise"}

SPLIT_ROLES = frozenset({"train_pool", "test"})
EVAL_ROLES = frozenset({"cv_validation", "test"})
EXCLUSION_REASONS = frozenset({"too_short", "low_detection_rate", "missing_joint",
                               "moved_from_spot"})  # last: frontend sessions only, see rep_screen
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

# Inference gold for unlabeled frontend sessions (data_pipeline/frontend.py; DBML G32). Feature columns
# match REP_FEATURES_SCHEMA so a trained model's column list applies unchanged; labels are dropped
# because the model supplies the decision.
SEGMENTATION_METHOD = "auto_knee_hysteresis_v1"
CALIBRATION_VERSION = "cal_v1"
CALIBRATION_STATUSES = frozenset({
    "ok", "no_calibration", "too_few_frames", "joints_not_visible", "out_of_frame",
    "not_still", "not_standing", "tilt_too_large",
})
LABEL_COLUMNS = ("label_correct", "label_source", "label_reviewed")

_session_fields = [field for field in REP_FEATURES_SCHEMA if field.name not in LABEL_COLUMNS]
_after_rep_index = [field.name for field in _session_fields].index("rep_index") + 1
_before_versions = [field.name for field in _session_fields].index("feature_set_version")
SESSION_REP_FEATURES_SCHEMA = pa.schema(
    [
        *_session_fields[:_after_rep_index],
        pa.field("start_frame", pa.int32(), nullable=False),
        pa.field("end_frame", pa.int32(), nullable=False),
        pa.field("start_ms", pa.int64(), nullable=False),
        pa.field("end_ms", pa.int64(), nullable=False),
        *_session_fields[_after_rep_index:_before_versions],
        pa.field("segmentation_method", pa.string(), nullable=False),
        pa.field("calibration_status", pa.string(), nullable=False),
        _float("camera_tilt_deg"),
        *_session_fields[_before_versions:],
        # Nullable abduction measurements share the offline exercise-model contract.
        *[_float(name) for name in (
            "arm_peak_elevation_deg", "arm_elbow_min_deg", "arm_plane_deg",
            "arm_shoulder_hike_norm", "arm_trunk_side_lean_deg", "leg_peak_abduction_deg",
            "leg_knee_min_deg", "leg_forward_deg", "leg_hip_hike_norm", "leg_trunk_side_lean_deg")],
        pa.field("moving_side", pa.string(), nullable=True),
    ],
    metadata=_SCHEMA_METADATA,
)

SESSION_CALIBRATION_SCHEMA = pa.schema(
    [
        pa.field("recording_id", pa.string(), nullable=False),
        pa.field("participant_id", pa.string(), nullable=False),
        pa.field("calibration_version", pa.string(), nullable=False),
        pa.field("calibration_start_ms", pa.int64(), nullable=True),
        pa.field("calibration_end_ms", pa.int64(), nullable=True),
        pa.field("n_frames", pa.int32(), nullable=False),
        pa.field("frames_rejected_implausible", pa.int32(), nullable=False),  # whole session, not just the window
        pa.field("visible_frac", pa.float32(), nullable=True),
        pa.field("in_frame_frac", pa.float32(), nullable=True),
        pa.field("motion_std_m", pa.float32(), nullable=True),
        pa.field("calibration_status", pa.string(), nullable=False),
        _float("camera_tilt_deg"),
        _float("up_x"),
        _float("up_y"),
        _float("up_z"),
        # Row-major 3x3 rotation applied to world landmarks; identity unless status is ok.
        pa.field("rotation", pa.list_(pa.field("element", pa.float32(), nullable=False)), nullable=False),
        _float("thigh_length_m"),
        _float("shank_length_m"),
        _float("torso_length_m"),
        _float("knee_stand_ref_deg"),
        pa.field("gold_run_id", pa.string(), nullable=False),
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
