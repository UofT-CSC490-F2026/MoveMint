from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.app import baselines, patient_api
from backend.app.deps import ApiError


@pytest.mark.parametrize("mode", ["heuristic", "llm"])
def test_every_exercise_needs_a_baseline(monkeypatch, mode):
    """Your care team shows you each exercise first, sit-to-stand included, in any feedback mode."""
    monkeypatch.setenv("FORM_FEEDBACK_MODE", mode)
    monkeypatch.setattr(baselines, "current_baselines", lambda *args: {})
    for exercise_id in ("sit_to_stand", "arm_abduction"):
        with pytest.raises(ApiError):
            baselines.require_baseline(Mock(), "patient", exercise_id)


def test_today_locks_sit_to_stand_without_a_baseline(monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    items = [SimpleNamespace(id=1, exercise_id="sit_to_stand", minutes=3),
             SimpleNamespace(id=2, exercise_id="arm_abduction", minutes=2)]
    monkeypatch.setattr(patient_api, "scheduled_items", lambda *args: items)
    monkeypatch.setattr(patient_api, "current_baselines", lambda *args: {})
    monkeypatch.setattr(patient_api, "prescription_view", lambda item: {})
    monkeypatch.setattr(patient_api, "recent_plan_change", lambda *args: None)
    db = Mock()
    db.scalars.return_value = []
    today = patient_api.today_view(db, SimpleNamespace(id="patient", first_name="Ada"),
                                  SimpleNamespace(status="active", timezone="America/Toronto"),
                                  datetime(2026, 11, 27, 15, tzinfo=timezone.utc))
    assert [item["status"] for item in today["plan"]] == ["locked", "locked"]


def test_approval_uses_the_reference_check_stored_at_recording(monkeypatch):
    assert baselines.approvable_reps({"baselineCheck": {"usableReps": 2}}) == 2
    # Older recordings without a stored check are rechecked; missing feature files count as none.
    monkeypatch.setattr(baselines, "baseline_check", Mock(side_effect=FileNotFoundError))
    assert baselines.approvable_reps({"reps": [{"is_usable": True}] * 3}) == 0
