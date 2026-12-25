"""Preparation uses authenticated scope and leaves recording storage untouched."""

from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from fastapi.testclient import TestClient

from backend.app import main, sessions_api
from backend.app.config import Settings
from backend.app.deps import get_current_user, get_db
from backend.app.sessions import SessionProcessor


@pytest.mark.parametrize("exercise,view", [("sit_to_stand", "front"), ("arm_abduction", "front"), ("side_leg_raise", "front")])
def test_preparation_warms_only_approved_references_for_authenticated_patient(monkeypatch, exercise, view):
    processor = Mock(spec=SessionProcessor)
    processor.analysis = Mock(fast_live_enabled=True)
    processor.analysis.settings.return_value = {"status": "ready", "fast_live_enabled": True}
    processor.live_inference = Mock()
    processor.live_inference.prepare.return_value = 3
    user = SimpleNamespace(id="patient", participant_id="own", role="patient")
    db = Mock()
    monkeypatch.setattr(sessions_api, "require_active", Mock())
    monkeypatch.setattr(sessions_api, "require_baseline", Mock())
    monkeypatch.setattr(sessions_api, "pipeline_baseline_sessions", lambda *args: (["approved"], ["excluded"]))
    monkeypatch.setattr(sessions_api, "coaching_references", lambda *args: ["approved"])
    app = main.create_app(Settings(database_url="unused", frontend_config=None), processor=processor)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    response = client.post("/api/coaching/prepare", json={"exercise_id": exercise, "camera_view": view, "participant_id": "other"})
    assert response.status_code == 200
    assert response.json()["reference_reps_used"] == 3
    processor.live_inference.prepare.assert_called_once_with("own", exercise, view, ["approved"])
    processor.analysis.settings.assert_called_once_with(exercise)
    db.add.assert_not_called()
    db.commit.assert_not_called()
    app.dependency_overrides.pop(get_current_user)
    assert client.post("/api/coaching/prepare", json={"exercise_id": "sit_to_stand"}).status_code == 401


@pytest.mark.parametrize("exercise_id", [["sit_to_stand"], {"id": "sit_to_stand"}])
def test_preparation_rejects_non_string_exercise_id(exercise_id):
    user = SimpleNamespace(id="patient", participant_id="own", role="patient")
    app = main.create_app(Settings(database_url="unused", frontend_config=None), processor=Mock(spec=SessionProcessor))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: Mock()
    response = TestClient(app).post("/api/coaching/prepare", json={"exercise_id": exercise_id})
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"
