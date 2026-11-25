"""Validate canonical mapper rows before converting them to Arrow tables.

Functions raise ValueError with a field/row path on the first invalid value.
Validate the complete output with validate_dataset before publishing it. Checks
only cover the supplied rows, not previously written files or a live registry.
"""

import math
from functools import lru_cache
from collections.abc import Mapping, Sequence
from numbers import Integral, Real

import pyarrow as pa

from .schema import (
    CAMERA_VIEWS, LABEL_SOURCES, LANDMARK_STRUCT, POSE_FRAME_SCHEMA, RECORDING_SCHEMA, REP_ANNOTATION_SCHEMA,
    REQUIRED_METADATA_KEYS, SEGMENTATIONS, TIMESTAMP_SOURCES,
)


def _fail(path, message):
    raise ValueError(f"{path}: {message}")


@lru_cache(maxsize=128)
def _field_plan(fields):
    """Compile immutable Arrow fields once, not for every joint in every frame."""
    plan = []
    for field in fields:
        dtype = field.type
        kind = next((name for name, check in (
            ("string", pa.types.is_string), ("boolean", pa.types.is_boolean),
            ("integer", pa.types.is_integer), ("floating", pa.types.is_floating),
            ("list", pa.types.is_list), ("struct", pa.types.is_struct),
        ) if check(dtype)), None)
        plan.append((field, kind))
    return frozenset(field.name for field in fields), tuple(plan)


def _validate_fields(row, fields, path):
    if not isinstance(row, Mapping):
        _fail(path, "expected a mapping of field names to values")
    names, plan = _field_plan(tuple(fields))
    unknown = set(row) - names
    if unknown:
        _fail(path, f"unexpected fields {sorted(unknown, key=str)}")
    for field, kind in plan:
        value = row.get(field.name)
        field_path = f"{path}.{field.name}"
        if value is None:
            if not field.nullable:
                _fail(field_path, "required value is missing or null")
            continue
        dtype = field.type
        if kind == "string":
            if not isinstance(value, str):
                _fail(field_path, "expected a string")
        elif kind == "boolean":
            if type(value) is not bool:
                _fail(field_path, "expected a boolean")
        elif kind == "integer":
            if isinstance(value, bool) or not isinstance(value, Integral):
                _fail(field_path, "expected an integer")
            limit = 2 ** (dtype.bit_width - 1)
            if not -limit <= value < limit:
                _fail(field_path, f"outside {dtype} range")
        elif kind == "floating":
            if isinstance(value, bool) or not isinstance(value, Real):
                _fail(field_path, "expected a finite number")
            if not math.isfinite(value) or abs(value) > 3.4028234663852886e38:
                _fail(field_path, "expected a finite value within float32 range")
        elif kind == "list":
            if not isinstance(value, (list, tuple)):
                _fail(field_path, "expected a list or tuple")
            for index, item in enumerate(value):
                _validate_fields(item, dtype.value_type, f"{field_path}[{index}]")
        elif kind == "struct":
            _validate_fields(value, list(dtype), field_path)


def _nonnegative(row, names, path):
    for name in names:
        if row[name] < 0:
            _fail(f"{path}.{name}", "must be nonnegative")


def _unique(row, fields, seen, path):
    key = tuple(row[name] for name in fields)
    if key in seen:
        _fail(path, f"duplicate key {key}")
    seen.add(key)


def validate_recordings(recordings, *, exercise_ids=None):
    """Check recording rows; optionally check IDs against an exercise registry."""
    seen = set()
    exercise_ids = None if exercise_ids is None else set(exercise_ids)
    for index, row in enumerate(recordings):
        path = f"Recording[{index}]"
        _validate_fields(row, RECORDING_SCHEMA, path)
        for name in ("recording_id", "exercise_id", "participant_id", "source_dataset"):
            if not row[name].strip():
                _fail(f"{path}.{name}", "must not be empty")
        _nonnegative(row, ("frame_count", "duration_ms"), path)
        _unique(row, ("recording_id",), seen, path)
        if exercise_ids is not None and row["exercise_id"] not in exercise_ids:
            _fail(f"{path}.exercise_id", "not found in exercise registry")
        if row.get("camera_view") is not None and row["camera_view"] not in CAMERA_VIEWS:
            _fail(f"{path}.camera_view", f"must be one of {sorted(CAMERA_VIEWS)} or null")


def validate_landmarks(landmarks, *, path="landmarks"):
    """Check an optional nonempty subset of unique MediaPipe joint IDs."""
    if landmarks is None:
        return
    if not isinstance(landmarks, (list, tuple)) or not 1 <= len(landmarks) <= 33:
        _fail(path, "expected between 1 and 33 landmarks")
    for index, landmark in enumerate(landmarks):
        landmark_path = f"{path}[{index}]"
        _validate_fields(landmark, LANDMARK_STRUCT, landmark_path)
    _validate_landmark_values(landmarks, path=path)


def _validate_landmark_values(landmarks, *, path):
    """Semantic checks after recursive Arrow field validation, once per list."""
    if landmarks is None:
        return
    if not 1 <= len(landmarks) <= 33:
        _fail(path, "expected between 1 and 33 landmarks")
    for index, landmark in enumerate(landmarks):
        landmark_path = f"{path}[{index}]"
        for name in ("visibility", "presence"):
            value = landmark.get(name)
            if value is not None and not 0 <= value <= 1:
                _fail(f"{landmark_path}.{name}", "must be between 0 and 1")
    joint_ids = [landmark["joint_id"] for landmark in landmarks]
    if len(set(joint_ids)) != len(joint_ids) or not set(joint_ids) <= set(range(33)):
        _fail(path, "joint IDs must be unique and between 0 and 32")
    # Normalized image coordinates can fall outside the image; do not clamp them.


def _recording_for(row, recordings_by_id, path):
    recording = recordings_by_id.get(row["recording_id"])
    if recording is None:
        _fail(f"{path}.recording_id", "not found in recording manifest")
    return recording


def validate_pose_frames(frames, recordings, *, require_complete=True):
    """Check frame keys, poses, bounds, and timestamps in original frame order.

    By default every original frame must be represented, including failures.
    Set require_complete=False for partial batches; run the full check later.
    Input rows need not be sorted. Equal millisecond timestamps are allowed.
    """
    validate_recordings(recordings)
    recordings_by_id = {row["recording_id"]: row for row in recordings}
    seen = set()
    timestamps = {recording_id: {} for recording_id in recordings_by_id}
    for index, row in enumerate(frames):
        path = f"PoseFrame[{index}]"
        _validate_fields(row, POSE_FRAME_SCHEMA, path)
        recording = _recording_for(row, recordings_by_id, path)
        _nonnegative(row, ("frame_index", "timestamp_ms"), path)
        if row["frame_index"] >= recording["frame_count"]:
            _fail(f"{path}.frame_index", "must be less than recording frame_count")
        if row["timestamp_ms"] > recording["duration_ms"]:
            _fail(f"{path}.timestamp_ms", "exceeds recording duration_ms")
        _unique(row, ("recording_id", "frame_index"), seen, path)
        image = row.get("image_landmarks")
        world = row.get("world_landmarks")
        if not row["pose_detected"] and (image is not None or world is not None
                                         or row.get("hip_world_offset") is not None):
            _fail(path, "failed detection requires landmark lists and hip_world_offset to be null")
        # _validate_fields above already checked nested landmark field types.
        _validate_landmark_values(image, path=f"{path}.image_landmarks")
        _validate_landmark_values(world, path=f"{path}.world_landmarks")
        timestamps[row["recording_id"]][row["frame_index"]] = row["timestamp_ms"]

    for recording_id, frame_times in timestamps.items():
        if require_complete and len(frame_times) != recordings_by_id[recording_id]["frame_count"]:
            _fail(f"PoseFrame[{recording_id!r}]", "missing original frames")
        ordered_times = [timestamp for _, timestamp in sorted(frame_times.items())]
        if any(current < previous for previous, current in zip(ordered_times, ordered_times[1:])):
            _fail(f"PoseFrame[{recording_id!r}]", "timestamps decrease in frame order")


def validate_rep_annotations(annotations, recordings):
    """Check repetition keys, correctness labels, and half-open boundaries."""
    validate_recordings(recordings)
    recordings_by_id = {row["recording_id"]: row for row in recordings}
    seen = set()
    for index, row in enumerate(annotations):
        path = f"RepAnnotation[{index}]"
        _validate_fields(row, REP_ANNOTATION_SCHEMA, path)
        recording = _recording_for(row, recordings_by_id, path)
        _nonnegative(row, ("rep_index", "start_frame", "end_frame", "start_ms", "end_ms"), path)
        _unique(row, ("recording_id", "rep_index"), seen, path)
        if not row["start_frame"] < row["end_frame"] <= recording["frame_count"]:
            _fail(path, "require start_frame < end_frame <= recording frame_count")
        if not row["start_ms"] < row["end_ms"] <= recording["duration_ms"]:
            _fail(path, "require start_ms < end_ms <= recording duration_ms")
        if row["label_source"] not in LABEL_SOURCES:
            _fail(f"{path}.label_source", f"must be one of {sorted(LABEL_SOURCES)}")
        if row["label_source"] in ("manual_review", "video_level") and row.get("reviewed") is None:
            _fail(f"{path}.reviewed", f"required when label_source is {row['label_source']}")


def validate_metadata(metadata):
    """Check the provenance keys every adapter must write to Parquet metadata."""
    for key in REQUIRED_METADATA_KEYS:
        value = metadata.get(key)
        if not isinstance(value, str) or not value.strip():
            _fail(f"metadata.{key}", "required nonempty string")
    if metadata["timestamp_source"] not in TIMESTAMP_SOURCES:
        _fail("metadata.timestamp_source", f"must be one of {sorted(TIMESTAMP_SOURCES)}")
    if metadata["segmentation"] not in SEGMENTATIONS:
        _fail("metadata.segmentation", f"must be one of {sorted(SEGMENTATIONS)}")
    if metadata["timestamp_source"] == "derived_fixed_rate":
        try:
            fps = float(metadata.get("nominal_fps", ""))
        except ValueError:
            fps = math.nan
        if not math.isfinite(fps) or fps <= 0:
            _fail("metadata.nominal_fps", "positive number required for derived_fixed_rate")


def validate_dataset(recordings, frames, annotations, *, exercise_ids=None):
    """Validate complete canonical row sequences before writing Parquet.

    Pass lists/tuples, not single-use generators. exercise_ids is optional until
    an exercise registry is available. No database connection is needed.
    """
    for name, rows in (("recordings", recordings), ("frames", frames), ("annotations", annotations)):
        if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
            _fail(name, "expected a reusable row sequence such as a list")
    validate_recordings(recordings, exercise_ids=exercise_ids)
    validate_pose_frames(frames, recordings)
    validate_rep_annotations(annotations, recordings)
