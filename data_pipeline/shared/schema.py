"""Arrow schemas for the Parquet tables in data_pipeline/diagrams/data-schema.dbml.

Registry tables remain in Postgres. LandmarkStruct is a nested type, not a
separate Parquet table. Keys, references, landmark counts, and value ranges
require application validation; these schemas describe storage types only.
"""

import pyarrow as pa


SCHEMA_VERSION = "3"
_SCHEMA_METADATA = {b"schema_version": SCHEMA_VERSION.encode("utf-8")}

# Canonical exercise IDs; adapters must write these spellings (Postgres Exercise registry).
EXERCISE_IDS = frozenset({"sit_to_stand", "single_leg_balance", "tandem_stance",
                          "semi_tandem_stance", "standing_straight_leg_raise",
                          "shoulder_abduction", "side_leg_raise"})

# A landmark counts as present when finite and visibility is null or >= this.
# Null visibility means the sensor gives no confidence (Kinect), not "invisible".
MIN_VISIBILITY = 0.5

# Parquet key-value metadata every adapter must supply. Extra keys are allowed.
# Each dataset folder holds one pose extraction, named by pose_model_version.
REQUIRED_METADATA_KEYS = (
    "source_dataset", "sensor", "pose_model_version", "landmark_mapping",
    "world_origin", "timestamp_source", "segmentation",
)
TIMESTAMP_SOURCES = frozenset({"derived_fixed_rate", "source_pts"})  # derived_fixed_rate also needs nominal_fps
SEGMENTATIONS = frozenset({"dataset_segmented", "manual_review", "auto", "none"})
# video_level: an automatically segmented rep inherits its clip's reviewed label.
# assumed_normal: no form label exists; the rep is treated as correct because of the cohort
# and protocol (e.g. KINECAL healthy adults). Never counts as a reviewed label.
LABEL_SOURCES = frozenset({"dataset", "manual_review", "video_level", "assumed_normal"})
CAMERA_VIEWS = frozenset({"front", "oblique", "side"})

LANDMARK_STRUCT = pa.struct(
    [
        pa.field("joint_id", pa.int16(), nullable=False),
        pa.field("x", pa.float32(), nullable=False),
        pa.field("y", pa.float32(), nullable=False),
        pa.field("z", pa.float32(), nullable=False),
        pa.field("visibility", pa.float32(), nullable=True),
        pa.field("presence", pa.float32(), nullable=True),
    ]
)

# The list itself can be null for an unavailable pose. Supplied lists contain
# landmark structs, never null elements. Version 2 permits nonempty subsets of
# MediaPipe IDs for other sensors; absent joints are omitted, never fabricated.
LANDMARK_LIST = pa.list_(pa.field("element", LANDMARK_STRUCT, nullable=False))

# Hip midpoint before per-frame re-centring: metres, MediaPipe axes, sensor frame.
# Null when the extractor does not report it (MediaPipe world landmarks).
HIP_OFFSET_STRUCT = pa.struct(
    [
        pa.field("x", pa.float32(), nullable=False),
        pa.field("y", pa.float32(), nullable=False),
        pa.field("z", pa.float32(), nullable=False),
    ]
)

RECORDING_SCHEMA = pa.schema(
    [
        pa.field("recording_id", pa.string(), nullable=False),
        pa.field("exercise_id", pa.string(), nullable=False),
        pa.field("participant_id", pa.string(), nullable=False),
        pa.field("source_dataset", pa.string(), nullable=False),
        pa.field("video_uri", pa.string(), nullable=True),
        pa.field("frame_count", pa.int32(), nullable=False),
        pa.field("duration_ms", pa.int64(), nullable=False),
        pa.field("camera_view", pa.string(), nullable=True),
    ],
    metadata=_SCHEMA_METADATA,
)

POSE_FRAME_SCHEMA = pa.schema(
    [
        pa.field("recording_id", pa.string(), nullable=False),
        pa.field("frame_index", pa.int32(), nullable=False),
        pa.field("timestamp_ms", pa.int64(), nullable=False),
        pa.field("pose_detected", pa.bool_(), nullable=False),
        pa.field("image_landmarks", LANDMARK_LIST, nullable=True),
        pa.field("world_landmarks", LANDMARK_LIST, nullable=True),
        pa.field("hip_world_offset", HIP_OFFSET_STRUCT, nullable=True),
    ],
    metadata=_SCHEMA_METADATA,
)

REP_ANNOTATION_SCHEMA = pa.schema(
    [
        pa.field("recording_id", pa.string(), nullable=False),
        pa.field("correct", pa.bool_(), nullable=False),
        pa.field("rep_index", pa.int32(), nullable=False),
        pa.field("start_frame", pa.int32(), nullable=False),
        pa.field("end_frame", pa.int32(), nullable=False),
        pa.field("start_ms", pa.int64(), nullable=False),
        pa.field("end_ms", pa.int64(), nullable=False),
        pa.field("label_source", pa.string(), nullable=False),
        pa.field("reviewed", pa.bool_(), nullable=True),
    ],
    metadata=_SCHEMA_METADATA,
)
