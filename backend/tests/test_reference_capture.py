import gzip
import json
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from data_pipeline.tests.frontend_fixtures import session_payload
from backend.app import main, models
from backend.app.config import Settings
from backend.app.deps import ApiError, get_current_user, get_db
from backend.app.reference_capture import select_reference_sessions
from backend.app.sessions import SessionProcessor


def test_reference_selection_requires_a_verified_own_matching_recording():
    user = SimpleNamespace(participant_id="own")
    payload = {"exercise_id": "sit_to_stand", "camera_view": "front", "reference_session_id": "mine"}
    db = Mock()
    db.scalars.return_value = [SimpleNamespace(session_id="mine", summary={"reference_capture": {"ready": True}, "camera_view": "front"})]
    assert select_reference_sessions(db, user, payload, ["clinic"]) == ["mine"]
    params = db.scalars.call_args[0][0].compile().params
    assert "own" in params.values()
    assert "sit_to_stand" in params.values()
    assert "mine" in params.values()
    db.scalars.return_value = [SimpleNamespace(session_id="mine", summary={"reference_capture": {"ready": True}, "camera_view": "side"})]
    with pytest.raises(ApiError):
        select_reference_sessions(db, user, payload, ["clinic"])
    db.scalars.return_value = [SimpleNamespace(session_id="mine", summary={"reference_capture": {"ready": False}, "camera_view": "front"})]
    with pytest.raises(ApiError):
        select_reference_sessions(db, user, payload, [])
    db.scalars.return_value = []  # no own row is returned for another patient's recording
    with pytest.raises(ApiError):
        select_reference_sessions(db, user, payload, [])


def test_reference_reuse_preserves_clinician_choice_and_falls_back_to_recent_own_capture():
    db = Mock()
    user = SimpleNamespace(participant_id="own")
    payload = {"exercise_id": "sit_to_stand", "camera_view": "front"}
    assert select_reference_sessions(db, user, payload, ["clinic"]) == ["clinic"]
    db.scalars.assert_not_called()
    db.scalars.return_value = [SimpleNamespace(session_id="recent", summary={"reference_capture": {"ready": True}, "camera_view": "front"})]
    assert select_reference_sessions(db, user, payload, []) == ["recent"]


def test_patient_capture_is_scoped_saved_separately_and_retryable(monkeypatch):
    payload = session_payload(3, fps=10, session_id="own-reference")
    processor = Mock(spec=SessionProcessor)
    summary = {"session_id": payload["session_id"], "recording_id": "recording", "paths": {"landed": "private/path"},
               "camera_view": "front", "reps": []}
    parsed = {**payload, "participant_id": "authenticated"}
    processor.process.return_value = (200, summary, parsed)
    db = Mock()
    db.scalar.return_value = None
    user = SimpleNamespace(id="patient-id", participant_id="authenticated", role="patient")
    monkeypatch.setattr(main, "require_active", Mock())
    monkeypatch.setattr(main, "reference_check", lambda _: {"usableReps": 3, "needed": 3, "ok": True})
    app = main.create_app(Settings(database_url="unused", frontend_config=None), processor=processor)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    response = client.post("/api/reference-sessions", content=gzip.compress(json.dumps(payload).encode()),
                           headers={"Content-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.json()["reference_capture"] == {"ready": True, "scope": "self_recorded"}
    args, options = processor.process.call_args
    assert json.loads(args[0])["participant_id"] == "authenticated"
    assert options == {"history_sessions": [], "reference_sessions": []}
    stored = db.add.call_args[0][0]
    assert isinstance(stored, models.Session)
    assert stored.purpose == "home"
    assert stored.recorded_by is None
    assert not isinstance(stored, models.ExerciseResult)
    db.scalar.return_value = SimpleNamespace(summary=response.json())
    processor.process.reset_mock()
    assert client.post("/api/reference-sessions", json=payload).json() == response.json()
    processor.process.assert_not_called()
    app.dependency_overrides.pop(get_current_user)
    assert client.post("/api/reference-sessions", json=payload).status_code == 401
