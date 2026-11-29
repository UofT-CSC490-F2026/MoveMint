"""Validate gold rows before converting them to Arrow tables.

Functions raise ValueError with a table/row path on the first invalid value.
"""

import math

import pyarrow as pa

from .gold_schema import (
    CALIBRATION_STATUSES, EVAL_ROLES, EXCLUSION_REASONS, PARTICIPANT_SPLIT_SCHEMA, REP_BASELINE_SCHEMA,
    REP_FEATURES_SCHEMA, REP_PREDICTION_SCHEMA, SESSION_CALIBRATION_SCHEMA, SESSION_REP_FEATURES_SCHEMA,
    SIGNAL_LEGS, SPLIT_ROLES, START_POSTURES,
)
from .schema import CAMERA_VIEWS


def _fail(path, message):
    raise ValueError(f"{path}: {message}")


def _check_fields(rows, schema, table):
    for i, row in enumerate(rows):
        path = f"{table}[{i}]"
        unknown = set(row) - set(schema.names)
        if unknown:
            _fail(path, f"unexpected fields {sorted(unknown)}")
        for field in schema:
            value = row.get(field.name)
            if value is None:
                if not field.nullable:
                    _fail(f"{path}.{field.name}", "required value is null")
            elif pa.types.is_floating(field.type) and not math.isfinite(value):
                _fail(f"{path}.{field.name}", "must be finite")


def _unique(rows, key, table):
    seen = set()
    for i, row in enumerate(rows):
        value = tuple(row[name] for name in key)
        if value in seen:
            _fail(f"{table}[{i}]", f"duplicate key {key}={value}")
        seen.add(value)


def _check_feature_values(row, path):
    """Checks shared by labeled rep_features and unlabeled session_rep_features rows."""
    if not 0 <= row["detection_rate"] <= 1:
        _fail(f"{path}.detection_rate", "must be in [0, 1]")
    fraction = row["rise_frac"]
    if fraction is not None and not 0 <= fraction <= 1:
        _fail(f"{path}.rise_frac", "must be in [0, 1]")
    for name, allowed in (("signal_leg", SIGNAL_LEGS), ("start_posture", START_POSTURES),
                          ("camera_view", CAMERA_VIEWS)):
        if row[name] is not None and row[name] not in allowed:
            _fail(f"{path}.{name}", f"must be one of {sorted(allowed)}")
    if row["signal_leg"] != "both" and row["knee_asymmetry_max_deg"] is not None:
        _fail(f"{path}.knee_asymmetry_max_deg", "must be null when only one leg is visible")
    if row["is_usable"] != (row["exclusion_reason"] is None):
        _fail(f"{path}.exclusion_reason", "must be set exactly when is_usable is false")
    if row["exclusion_reason"] not in EXCLUSION_REASONS | {None}:
        _fail(f"{path}.exclusion_reason", f"must be one of {sorted(EXCLUSION_REASONS)}")


def validate_features(rows, annotations):
    """annotations maps (recording_id, rep_index) to the silver RepAnnotation row."""
    _check_fields(rows, REP_FEATURES_SCHEMA, "rep_features")
    _unique(rows, ("recording_id", "rep_index", "feature_set_version"), "rep_features")
    for i, row in enumerate(rows):
        path = f"rep_features[{i}]"
        silver = annotations.get((row["recording_id"], row["rep_index"]))
        if silver is None:
            _fail(path, "no matching silver rep annotation")
        for gold_name, silver_name in (("label_correct", "correct"), ("label_source", "label_source"),
                                       ("label_reviewed", "reviewed")):
            if row[gold_name] != silver[silver_name]:
                _fail(f"{path}.{gold_name}", f"differs from silver {silver_name}")
        _check_feature_values(row, path)
    if len(rows) != len(annotations):
        _fail("rep_features", f"{len(rows)} rows for {len(annotations)} silver annotations")


def validate_session_features(rows, recordings):
    """recordings maps recording_id to its silver Recording row; reps must lie inside it."""
    _check_fields(rows, SESSION_REP_FEATURES_SCHEMA, "session_rep_features")
    _unique(rows, ("recording_id", "rep_index", "feature_set_version"), "session_rep_features")
    for i, row in enumerate(rows):
        path = f"session_rep_features[{i}]"
        recording = recordings.get(row["recording_id"])
        if recording is None:
            _fail(path, "recording_id not in silver recordings")
        if not 0 <= row["start_frame"] < row["end_frame"] <= recording["frame_count"]:
            _fail(path, "require 0 <= start_frame < end_frame <= recording frame_count")
        if not 0 <= row["start_ms"] < row["end_ms"] <= recording["duration_ms"]:
            _fail(path, "require 0 <= start_ms < end_ms <= recording duration_ms")
        if row["calibration_status"] not in CALIBRATION_STATUSES:
            _fail(f"{path}.calibration_status", f"must be one of {sorted(CALIBRATION_STATUSES)}")
        _check_feature_values(row, path)


def validate_calibrations(rows):
    _check_fields(rows, SESSION_CALIBRATION_SCHEMA, "session_calibrations")
    _unique(rows, ("recording_id", "calibration_version"), "session_calibrations")
    for i, row in enumerate(rows):
        path = f"session_calibrations[{i}]"
        if row["calibration_status"] not in CALIBRATION_STATUSES:
            _fail(f"{path}.calibration_status", f"must be one of {sorted(CALIBRATION_STATUSES)}")
        if len(row["rotation"]) != 9 or not all(math.isfinite(value) for value in row["rotation"]):
            _fail(f"{path}.rotation", "must hold 9 finite values (row-major 3x3)")


def validate_baselines(rows):
    _check_fields(rows, REP_BASELINE_SCHEMA, "rep_baselines")
    _unique(rows, ("participant_id", "exercise_id", "baseline_version"), "rep_baselines")


def validate_splits(rows, feature_rows):
    _check_fields(rows, PARTICIPANT_SPLIT_SCHEMA, "participant_splits")
    _unique(rows, ("participant_id", "split_version"), "participant_splits")
    for i, row in enumerate(rows):
        path = f"participant_splits[{i}]"
        if row["split_role"] not in SPLIT_ROLES:
            _fail(f"{path}.split_role", f"must be one of {sorted(SPLIT_ROLES)}")
        if (row["cv_fold"] is None) != (row["split_role"] == "test"):
            _fail(f"{path}.cv_fold", "required for train_pool and null for test")
    folds = [row["cv_fold"] for row in rows if row["cv_fold"] is not None]
    if len(folds) != len(set(folds)):
        _fail("participant_splits", "cv_fold values must be unique (one participant per fold)")
    roles = {}
    for row in rows:
        roles.setdefault(row["participant_id"], set()).add(row["split_role"])
    for row in feature_rows:
        participant_roles = roles.get(row["participant_id"], set())
        if len(participant_roles) != 1:
            _fail(f"participant_splits.{row['participant_id']}",
                  f"expected exactly one split role, found {sorted(participant_roles)}")


def validate_predictions(rows):
    _check_fields(rows, REP_PREDICTION_SCHEMA, "rep_predictions")
    _unique(rows, ("run_id", "recording_id", "rep_index"), "rep_predictions")
    for i, row in enumerate(rows):
        if row["eval_role"] not in EVAL_ROLES:
            _fail(f"rep_predictions[{i}].eval_role", f"must be one of {sorted(EVAL_ROLES)}")
        if not 0 <= row["predicted_proba_correct"] <= 1:
            _fail(f"rep_predictions[{i}].predicted_proba_correct", "must be in [0, 1]")
