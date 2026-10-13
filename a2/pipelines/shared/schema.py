"""Arrow schemas for the Parquet tables in a2/diagrams/data-schema.dbml.

Registry tables remain in Postgres. LandmarkStruct is a nested type, not a
separate Parquet table. Keys, references, landmark counts, and value ranges
require application validation; these schemas describe storage types only.
"""

import pyarrow as pa


SCHEMA_VERSION = "2"
_SCHEMA_METADATA = {b"schema_version": SCHEMA_VERSION.encode("utf-8")}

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

RECORDING_SCHEMA = pa.schema(
    [
        pa.field("recording_id", pa.string(), nullable=False),
        pa.field("exercise_id", pa.string(), nullable=False),
        pa.field("participant_id", pa.string(), nullable=False),
        pa.field("source_dataset", pa.string(), nullable=False),
        pa.field("video_uri", pa.string(), nullable=True),
        pa.field("frame_count", pa.int32(), nullable=False),
        pa.field("duration_ms", pa.int64(), nullable=False),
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
    ],
    metadata=_SCHEMA_METADATA,
)
