"""Malformed-data and missing-measurement tests at public validation boundaries."""

from copy import deepcopy

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from a2.pipelines.shared import features, gold_validation, gold_schema, validation
from form_analysis.data import load_gold
from test_form_analysis import synthetic_rows


@pytest.fixture
def frozen_gold(tmp_path):
    rows = synthetic_rows()
    splits = rows[["participant_id", "source_dataset", "split_role"]].drop_duplicates()
    splits["split_version"] = "split_v1"
    return tmp_path, rows.drop(columns="split_role"), splits


@pytest.mark.parametrize("fault, message", [
    ("duplicate", "unique"), ("null_key", "non-null"), ("null_person", "identities"),
    ("wrong_exercise", "sit_to_stand"), ("wrong_version", "feature_set_version"),
    ("null_label", "booleans"), ("bad_usable", "booleans"), ("synthetic", "synthetic"),
    ("unknown_role", "split role"), ("missing_split", "split assignment"), ("infinite", "infinite feature"),
])
def test_gold_rejects_ambiguous_identity_labels_versions_and_measurements(frozen_gold, fault, message):
    import pandas as pd
    directory, rows, splits = frozen_gold
    if fault == "duplicate": rows = pd.concat([rows, rows.iloc[:1]])
    elif fault == "null_key": rows.loc[0, "recording_id"] = None
    elif fault == "null_person": rows.loc[0, "participant_id"] = None
    elif fault == "wrong_exercise": rows.loc[0, "exercise_id"] = "walk"
    elif fault == "wrong_version": rows.loc[0, "feature_set_version"] = "unknown"
    elif fault == "null_label": rows["label_correct"] = None
    elif fault == "bad_usable": rows["is_usable"] = "yes"
    elif fault == "synthetic": rows.loc[0, "label_source"] = "synthetic"
    elif fault == "unknown_role": splits.loc[splits.index[0], "split_role"] = "validation"
    elif fault == "missing_split": splits = splits.iloc[1:]
    elif fault == "infinite": rows.loc[0, "knee_rom_deg"] = np.inf
    pq.write_table(pa.Table.from_pandas(rows, preserve_index=False), directory / "rep_features.parquet")
    pq.write_table(pa.Table.from_pandas(splits, preserve_index=False), directory / "participant_splits.parquet")
    with pytest.raises(ValueError, match=message):
        load_gold(directory)


def test_gap_fill_preserves_long_and_edge_gaps_without_mutating_caller():
    raw = np.array([np.nan, 1., np.nan, np.nan, 4., *([np.nan] * 4), 9., np.nan])
    original = raw.copy()
    filled = features._fill_short_gaps(raw)
    np.testing.assert_array_equal(raw, original)
    np.testing.assert_allclose(filled[1:5], [1, 2, 3, 4])
    assert np.isnan(filled[0]) and np.isnan(filled[-1]) and np.isnan(filled[5:9]).all()
    complete = np.arange(8.)
    assert not np.shares_memory(features._fill_short_gaps(complete), complete)


@pytest.mark.parametrize("point", [
    {"joint_id": 23, "x": None, "y": 0., "z": 0.},
    {"joint_id": 23, "x": 0., "y": np.nan, "z": 0.},
    {"joint_id": 23, "x": 0., "y": 0., "z": np.inf},
    {"joint_id": 23, "x": 0., "y": 0., "z": 0., "visibility": .1},
])
def test_landmark_hot_path_never_fabricates_missing_or_occluded_joints(point):
    result, detected = features.landmark_array([{"pose_detected": True, "world_landmarks": [point]}])
    assert detected.tolist() == [True]
    assert np.isnan(result).all()


def test_landmarks_ignore_undetected_frame_and_non_body_joint():
    point = {"joint_id": 23, "x": 0., "y": 1., "z": 2.}
    p, _ = features.landmark_array([{"pose_detected": False, "world_landmarks": [point]},
                                  {"pose_detected": True, "world_landmarks": [dict(point, joint_id=0)]}])
    assert np.isnan(p).all()


@pytest.mark.parametrize("change", [dict(joint_id=True), dict(joint_id=2**40), dict(x=np.inf),
    dict(x=True), dict(x="0"), dict(visibility=1.01), dict(presence=-.1), dict(extra=0)])
def test_landmark_validation_after_schema_cache_still_rejects_invalid_fields(change):
    point = dict(joint_id=23, x=0., y=1., z=2., visibility=.9, presence=.9)
    validation.validate_landmarks([point])  # prime the compiled schema plan
    with pytest.raises(ValueError):
        validation.validate_landmarks([{**point, **change}])


def required_row(schema):
    """A minimal valid typed row, with explicit semantic fields set by callers."""
    row = {}
    for field in schema:
        if field.nullable: row[field.name] = None
        elif pa.types.is_string(field.type): row[field.name] = "fixture"
        elif pa.types.is_boolean(field.type): row[field.name] = False
        elif pa.types.is_list(field.type): row[field.name] = []
        else: row[field.name] = 0
    return row


@pytest.fixture
def feature_row():
    row = required_row(gold_schema.REP_FEATURES_SCHEMA)
    row.update(is_usable=True, exclusion_reason=None, detection_rate=1., signal_leg="both",
               label_correct=True, label_source="dataset", label_reviewed=None)
    return row


@pytest.mark.parametrize("change, message", [
    ({"detection_rate": -1}, "detection_rate"), ({"rise_frac": 1.01}, "rise_frac"),
    ({"signal_leg": "unknown"}, "signal_leg"), ({"start_posture": "lying"}, "start_posture"),
    ({"camera_view": "above"}, "camera_view"), ({"signal_leg": "left", "knee_asymmetry_max_deg": 3.}, "asymmetry"),
    ({"is_usable": False}, "exclusion_reason"), ({"is_usable": False, "exclusion_reason": "unknown"}, "exclusion_reason"),
    ({"label_correct": False}, "differs"), ({"trunk_lean_max_deg": np.inf}, "finite"),
    ({"unknown": 1}, "unexpected"), ({"recording_id": None}, "null"),
])
def test_gold_semantics_reject_invalid_features_and_label_drift(feature_row, change, message):
    annotation = dict(correct=True, label_source="dataset", reviewed=None)
    key = (feature_row["recording_id"], feature_row["rep_index"])
    with pytest.raises(ValueError, match=message):
        gold_validation.validate_features([{**feature_row, **change}], {key: annotation})


def test_gold_requires_exact_annotation_identity_and_count(feature_row):
    with pytest.raises(ValueError, match="matching"):
        gold_validation.validate_features([feature_row], {})
    annotation = dict(correct=True, label_source="dataset", reviewed=None)
    with pytest.raises(ValueError, match="rows for"):
        gold_validation.validate_features([feature_row], {("fixture", 0): annotation, ("extra", 0): annotation})
    with pytest.raises(ValueError, match="duplicate"):
        gold_validation.validate_features([feature_row, deepcopy(feature_row)], {("fixture", 0): annotation})


@pytest.mark.parametrize("change, message", [({"calibration_status": "unknown"}, "calibration_status"),
    ({"rotation": [1.]}, "9 finite"), ({"rotation": [np.nan] * 9}, "9 finite")])
def test_calibration_schema_rejects_invalid_rotation_and_status(change, message):
    row = required_row(gold_schema.SESSION_CALIBRATION_SCHEMA)
    row.update(calibration_status="ok", rotation=np.eye(3).ravel().tolist())
    with pytest.raises(ValueError, match=message): gold_validation.validate_calibrations([{**row, **change}])


@pytest.mark.parametrize("change, message", [({"split_role": "unknown"}, "split_role"), ({"cv_fold": None}, "required"),
    ({"split_role": "test", "cv_fold": 0}, "null")])
def test_split_validation_preserves_participant_boundaries(change, message):
    row = required_row(gold_schema.PARTICIPANT_SPLIT_SCHEMA)
    row.update(split_role="train_pool", cv_fold=0)
    with pytest.raises(ValueError, match=message): gold_validation.validate_splits([{**row, **change}], [])


def test_prediction_validation_rejects_bad_role_and_probability():
    row = required_row(gold_schema.REP_PREDICTION_SCHEMA)
    row.update(eval_role="test", predicted_proba_correct=.5)
    gold_validation.validate_predictions([row])
    for change in ({"eval_role": "train"}, {"predicted_proba_correct": 1.01}):
        with pytest.raises(ValueError): gold_validation.validate_predictions([{**row, **change}])
