"""Exercise gold must use the same splitting algorithm as sit-to-stand."""
from datetime import datetime, timezone

import pytest

from data_pipeline.exercise_gold import exercise_splits, SPLIT_VERSION
from data_pipeline.shared.splits import assign_splits

NOW = datetime(2026, 11, 29, tzinfo=timezone.utc)


def rows(people=10, exercise="shoulder_abduction", source="ui_prmd"):
    return [{"exercise_id": exercise, "participant_id": f"{source}:s{i:02}", "source_dataset": source,
             "label_correct": label} for i in range(1, people + 1) for label in (True, False)]


def test_same_seeded_draw_as_sts_guarantees_test_and_unique_loso_folds():
    for n in (3, 5, 10):
        data = rows(n)
        actual = exercise_splits(data, created_at=NOW)
        expected = assign_splits({r["participant_id"]: ("ui_prmd", {True, False}) for r in data},
                                 split_version=SPLIT_VERSION, created_at=NOW)
        assert actual == [{"exercise_id": "shoulder_abduction", **r} for r in expected]
        assert sum(r["split_role"] == "test" for r in actual) == 2
        assert all(r["cv_fold"] is None for r in actual if r["split_role"] == "test")
        folds = [r["cv_fold"] for r in actual if r["split_role"] == "train_pool"]
        assert sorted(folds) == list(range(n - 2))
        assert exercise_splits(list(reversed(data)), created_at=NOW) == actual


def test_each_dataset_has_its_own_test_quota_and_exercises_have_separate_keys():
    data = rows(5) + rows(5, source="rehab24") + rows(5, exercise="side_leg_raise")
    split = exercise_splits(data, created_at=NOW)
    assert len({(r["exercise_id"], r["participant_id"]) for r in split}) == 15
    for exercise, source in { (r["exercise_id"], r["source_dataset"]) for r in data }:
        assert sum(r["split_role"] == "test" for r in split if
                   r["exercise_id"] == exercise and r["source_dataset"] == source) == 2


def test_previous_roles_folds_and_timestamps_are_preserved_when_data_grows():
    previous = exercise_splits(rows(5), created_at=NOW)
    updated = exercise_splits(rows(7) + rows(5, exercise="side_leg_raise"), previous=previous,
                              seed=999, created_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
    by_key = {(r["exercise_id"], r["participant_id"]): r for r in updated}
    assert all(by_key[(r["exercise_id"], r["participant_id"])] == r for r in previous)
    new = [r for r in updated if r["exercise_id"] == "shoulder_abduction" and r["participant_id"] in ("ui_prmd:s06", "ui_prmd:s07")]
    assert all(r["split_role"] == "train_pool" for r in new)
    assert {r["cv_fold"] for r in new} == {3, 4}


def test_old_hash_split_requires_explicit_migration_and_tiny_dataset_fails():
    with pytest.raises(ValueError, match="fresh seeded split"):
        exercise_splits(rows(), previous=[{"participant_id": "ui_prmd:s01", "split_version": "exercise_participant_hash_v1"}])
    with pytest.raises(ValueError, match="held-out test set"):
        exercise_splits(rows(1))
    with pytest.raises(ValueError, match="Duplicate"):
        previous = exercise_splits(rows(5))
        exercise_splits(rows(5), previous=previous + previous)


def test_unlabelled_sources_follow_shared_single_class_policy():
    data = [{**r, "label_correct": None} for r in rows(5, source="unlabelled")]
    split = exercise_splits(data, created_at=NOW)
    assert all(r["split_role"] == "test" and r["cv_fold"] is None for r in split)
