"""A clinic capture validates its own reps without processing old recordings."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient

from backend.app import main, sessions_api
from backend.app.config import Settings
from backend.app.deps import get_db, require_clinician
from backend.app.sessions import SessionProcessor
from data_pipeline.tests.frontend_fixtures import session_payload


def test_baseline_upload_processes_only_the_candidate(monkeypatch):
    processor = Mock(spec=SessionProcessor)
    payload = session_payload(session_id="candidate")
    summary = {"session_id": "candidate", "participant_id": "patient"}
    processor.process.return_value = (200, summary, payload)
    app = main.create_app(Settings(database_url="unused", frontend_config=None), processor=processor)
    app.dependency_overrides[require_clinician] = lambda: SimpleNamespace(id="clinician")
    app.dependency_overrides[get_db] = lambda: Mock()
    monkeypatch.setattr(sessions_api, "patient_for", lambda *a: (SimpleNamespace(participant_id="patient", id="patient"), None))
    monkeypatch.setattr(sessions_api, "save_session", Mock())
    monkeypatch.setattr(sessions_api, "record", Mock())
    monkeypatch.setattr(sessions_api, "store_baseline_check", Mock())
    monkeypatch.setattr(sessions_api, "baseline_check", lambda s: {"usableReps": 3, "needed": 3, "ok": True})
    response = TestClient(app).post("/api/patients/9504b17d-1e35-4256-b1d3-2c3b462f4bfe/baseline-sessions", json=payload)
    assert response.status_code == 200, response.text
    body, = processor.process.call_args.args
    assert json.loads(body)["participant_id"] == "patient"
    assert processor.process.call_args.kwargs == {"history_sessions": [], "reference_sessions": []}
