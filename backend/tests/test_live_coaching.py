"""Streaming API contract without a database or external model request."""

import gzip
import json
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pytest

from data_pipeline.tests.frontend_fixtures import session_payload
from backend.app import main, sessions_api
from backend.app.config import Settings
from backend.app.deps import ApiError, get_current_user, get_db


@pytest.fixture
def coaching_api(monkeypatch):
    user = SimpleNamespace(id="patient-id", participant_id="patient-real", role="patient")
    processor = Mock()
    processor.preview.return_value = iter([
        {"type": "snapshot", "summary": {"reps": []}},
        {"type": "rep_feedback", "rep_index": 0, "feedback": {"status": "generated", "summary": "Use the chair."}},
        {"type": "complete", "summary": {"reps": []}},
    ])
    fake_db = Mock()
    fake_db.scalars.return_value = ["approved"]
    app = main.create_app(Settings(database_url="unused", frontend_config=None), processor=processor)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: fake_db
    monkeypatch.setattr(sessions_api, "require_active", Mock())
    monkeypatch.setattr(sessions_api, "require_baseline", Mock())
    monkeypatch.setattr(sessions_api, "pipeline_baseline_sessions", lambda *args: (["approved"], ["rejected"]))
    monkeypatch.setattr(sessions_api, "coaching_references", lambda *args: ["approved"])
    return app, TestClient(app), processor, fake_db, user


@pytest.mark.parametrize("exercise", ["sit_to_stand", "arm_abduction", "side_leg_raise"])
def test_stream_is_authenticated_scoped_and_does_not_save_partial_sets(coaching_api, exercise):
    app, client, processor, db, user = coaching_api
    payload = {**session_payload(), "exercise_id": exercise}
    response = client.post("/api/coaching", content=gzip.compress(json.dumps(payload).encode()),
                           headers={"Content-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert response.headers["cache-control"] == "no-store"
    assert [json.loads(line)["type"] for line in response.text.splitlines()] == ["snapshot", "rep_feedback", "complete"]
    args, options = processor.preview.call_args
    assert json.loads(args[0])["participant_id"] == user.participant_id
    assert options == {"history_sessions": ["approved"], "reference_sessions": ["approved"]}
    db.add.assert_not_called()
    db.commit.assert_not_called()
    sessions_api.require_baseline.assert_called_once_with(db, user.id, exercise)
    app.dependency_overrides.pop(get_current_user)
    assert client.post("/api/coaching", json=session_payload()).status_code == 401


def test_demo_uses_only_the_current_recording_without_clinic_approval(coaching_api):
    _, client, processor, _, _ = coaching_api
    payload = {**session_payload(), "demo_self_baseline": True}
    response = client.post("/api/coaching", json=payload, headers={"X-Demo-Self-Baseline": "true"})
    assert response.status_code == 200
    sessions_api.require_baseline.assert_not_called()
    assert processor.preview.call_args.kwargs["history_sessions"] == []
    assert processor.preview.call_args.kwargs["reference_sessions"] == [payload["session_id"]]


def test_clinicians_and_patients_without_baselines_cannot_request_coaching(coaching_api, monkeypatch):
    _, client, processor, _, user = coaching_api
    user.role = "clinician"
    assert client.post("/api/coaching", json=session_payload()).status_code == 403
    user.role = "patient"
    monkeypatch.setattr(sessions_api, "require_baseline", Mock(side_effect=ApiError(403, "Needs baseline", "needs_baseline")))
    response = client.post("/api/coaching", json=session_payload())
    assert response.status_code == 403 and response.json()["code"] == "needs_baseline"
    processor.preview.assert_not_called()


def test_bad_payload_is_rejected_before_streaming(coaching_api):
    _, client, processor, _, _ = coaching_api
    payload = session_payload()
    payload["frames"] = []
    assert client.post("/api/coaching", json=payload).status_code == 422
    processor.preview.assert_not_called()


def test_delivered_cues_survive_the_result_schema():
    from backend.app.patient_api import LiveSummary

    cue = {"text": "Lower back toward the chair comfortably.", "repIndex": 2, "latencyMs": 90000}
    summary = LiveSummary.model_validate({"version": 1, "coaching": [cue]})
    assert summary.model_dump(by_alias=True)["coaching"] == [cue]
