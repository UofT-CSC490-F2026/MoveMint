import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from a2.pipelines.shared.config import FrontendConfig
from a2.pipelines.tests.frontend_fixtures import session_payload
from backend.app import models
from backend.app.main import create_app
from backend.app.sessions import MAX_BODY_BYTES, SessionProcessor

SUMMARY_KEYS = {"session_id", "recording_id", "participant_id", "timings_s", "silver", "calibration",
                "reps", "baseline", "sessions_in_run", "paths"}
SILVER_KEYS = {"frames_received", "frames_kept", "frames_detected", "detection_rate",
               "frames_dropped_duplicate_time", "frames_multi_or_no_pose", "frames_incomplete_landmarks",
               "duration_ms", "median_fps", "max_frame_gap_ms", "pose_model_version"}


def post(client, payload):
    return client.post("/api/sessions", content=json.dumps(payload),
                       headers={"Content-Type": "application/json"})


def test_list_starts_empty(client):
    response = client.get("/api/sessions")
    assert response.status_code == 200
    assert response.json() == []


def test_post_processes_session(client, data_dirs):
    response = post(client, session_payload(n_reps=3, session_id="sess-a", participant_id="p-1"))
    assert response.status_code == 200, response.text
    summary = response.json()
    assert set(summary) == SUMMARY_KEYS
    assert set(summary["silver"]) == SILVER_KEYS
    assert set(summary["timings_s"]) == {"land", "silver", "gold"}
    assert summary["session_id"] == "sess-a"
    assert summary["participant_id"] == "frontend:p-1"  # the pipeline namespaces IDs by source
    assert summary["calibration"]["calibration_status"] == "ok"
    assert len(summary["reps"]) == 3
    assert summary["baseline"]["participant_id"] == "frontend:p-1"
    assert summary["sessions_in_run"] == 1
    assert Path(summary["paths"]["landed"]).is_file()
    assert (Path(data_dirs.gold_uri).parent / "debug" / "sess-a.json").is_file()


def test_list_is_newest_first_and_baseline_spans_sessions(client):
    post(client, session_payload(n_reps=3, session_id="sess-1", participant_id="p-1",
                                 captured_at="2026-10-23T14:00:00Z"))
    second = post(client, session_payload(n_reps=2, session_id="sess-2", participant_id="p-1",
                                          captured_at="2026-10-24T14:00:00Z")).json()
    assert second["sessions_in_run"] == 2
    assert [s["session_id"] for s in client.get("/api/sessions").json()] == ["sess-2", "sess-1"]


def test_duplicate_session_conflicts(client):
    payload = session_payload(session_id="sess-dup", participant_id="p-1")
    assert post(client, payload).status_code == 200
    response = post(client, payload)
    assert response.status_code == 409
    assert response.json()["stage"] == "land"


def test_invalid_payload_is_unprocessable(client):
    payload = session_payload(participant_id="p-1")
    payload["exercise_id"] = "squat"
    response = post(client, payload)
    assert response.status_code == 422
    body = response.json()
    assert body["stage"] == "land" and "exercise_id" in body["error"] and body["landed"] is None


def test_malformed_json_is_unprocessable(client):
    response = client.post("/api/sessions", content=b"{not json")
    assert response.status_code == 422
    assert response.json()["stage"] == "land"


def test_empty_body_is_rejected(client):
    response = client.post("/api/sessions", content=b"")
    assert response.status_code == 413
    assert response.json() == {"error": f"body must be 1..{MAX_BODY_BYTES} bytes"}


def test_post_saves_a_row(client, db):
    summary = post(client, session_payload(session_id="sess-row", participant_id="p-1",
                                           captured_at="2026-10-23T14:00:00Z")).json()
    row = db.scalar(select(models.Session).where(models.Session.session_id == "sess-row"))
    assert row.participant_id == "p-1" and row.exercise_id == "sit_to_stand"
    assert row.captured_at.year == 2026 and row.status == "processed"
    assert row.landed_path == summary["paths"]["landed"]
    assert row.summary == summary


def test_sessions_survive_a_restart(settings, data_dirs, engine):
    """A new app (like restarting uvicorn) still lists earlier uploads, in the same shape."""
    first = TestClient(create_app(settings, SessionProcessor(data_dirs), engine))
    posted = post(first, session_payload(session_id="sess-keep", participant_id="p-1")).json()
    restarted = TestClient(create_app(settings, SessionProcessor(data_dirs), engine))
    assert restarted.get("/api/sessions").json() == [posted]


def test_failed_uploads_are_not_saved(client, db):
    payload = session_payload(participant_id="p-1")
    payload["exercise_id"] = "squat"
    assert post(client, payload).status_code == 422
    assert db.scalars(select(models.Session)).all() == []


def test_session_already_in_database_conflicts(settings, engine, tmp_path, client):
    """Same session_id landed somewhere else (e.g. another data folder): the database still refuses it."""
    payload = session_payload(session_id="sess-twice", participant_id="p-1")
    assert post(client, payload).status_code == 200
    elsewhere = FrontendConfig(*(str(tmp_path / "other" / part) for part in ("landing", "silver", "gold")))
    response = post(TestClient(create_app(settings, SessionProcessor(elsewhere), engine)), payload)
    assert response.status_code == 409
    assert response.json() == {"error": "session sess-twice was already uploaded", "stage": "save"}
