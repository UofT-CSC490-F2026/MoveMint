from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.app import baselines, patient_api
from backend.app.deps import ApiError


def test_only_heuristic_sit_to_stand_can_skip_baseline(monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    db = Mock()
    baselines.require_baseline(db, "patient", "sit_to_stand")
    db.scalars.assert_not_called()
    monkeypatch.setattr(baselines, "current_baselines", lambda *args: {})
    with pytest.raises(ApiError):
        baselines.require_baseline(db, "patient", "calf_raise")
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "llm")
    with pytest.raises(ApiError):
        baselines.require_baseline(db, "patient", "sit_to_stand")


def test_today_offers_baseline_free_sit_to_stand(monkeypatch):
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")
    items = [SimpleNamespace(id=1, exercise_id="sit_to_stand", minutes=3),
             SimpleNamespace(id=2, exercise_id="calf_raise", minutes=2)]
    monkeypatch.setattr(patient_api, "scheduled_items", lambda *args: items)
    monkeypatch.setattr(patient_api, "current_baselines", lambda *args: {})
    monkeypatch.setattr(patient_api, "prescription_view", lambda item: {})
    monkeypatch.setattr(patient_api, "recent_plan_change", lambda *args: None)
    db = Mock()
    db.scalars.return_value = []
    today = patient_api.today_view(db, SimpleNamespace(id="patient", first_name="Ada"),
                                  SimpleNamespace(status="active", timezone="America/Toronto"),
                                  datetime(2026, 11, 27, 15, tzinfo=timezone.utc))
    assert [item["status"] for item in today["plan"]] == ["next", "locked"]
