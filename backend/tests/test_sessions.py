import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from data_pipeline.shared.config import FrontendConfig
from data_pipeline.tests.frontend_fixtures import session_payload
from backend.app import models
from backend.app.main import create_app
from backend.app.sessions import MAX_BODY_BYTES, SessionProcessor

from .conftest import introduce, assign


@pytest.fixture(autouse=True)
def introduced(request):
    """Sit to stand is introduced for the patient, so these tests can upload (baselines: test_baselines.py)."""
    if "patient" in request.fixturenames:
        introduce(request.getfixturevalue("db"), request.getfixturevalue("patient"), "sit_to_stand")

SUMMARY_KEYS = {"session_id", "recording_id", "participant_id", "timings_s", "silver", "calibration",
                "reps", "baseline", "sessions_in_run", "paths", "camera_view", "form_analysis", "processing_cache"}
SILVER_KEYS = {"frames_received", "frames_kept", "frames_detected", "detection_rate",
               "frames_dropped_duplicate_time", "frames_multi_or_no_pose", "frames_incomplete_landmarks",
               "duration_ms", "median_fps", "max_frame_gap_ms", "pose_model_version"}


def post(client, payload):
    return client.post("/api/sessions", content=json.dumps(payload),
                       headers={"Content-Type": "application/json"})


def test_list_starts_empty(patient_client):
    response = patient_client.get("/api/sessions")
    assert response.status_code == 200
    assert response.json() == []


def test_post_processes_session(patient_client, patient, data_dirs):
    response = post(patient_client, session_payload(n_reps=3, session_id="sess-a", participant_id="whatever"))
    assert response.status_code == 200, response.text
    summary = response.json()
    assert set(summary) == SUMMARY_KEYS
    assert set(summary["silver"]) == SILVER_KEYS
    assert set(summary["timings_s"]) == {"land", "silver", "gold", "cache_lookup"}
    assert summary["session_id"] == "sess-a"
    # The server's participant_id, not what the browser sent (the pipeline prefixes the source).
    assert summary["participant_id"] == f"frontend:{patient.participant_id}"
    assert summary["calibration"]["calibration_status"] == "ok"
    assert len(summary["reps"]) == 3
    assert summary["baseline"]["participant_id"] == f"frontend:{patient.participant_id}"
    assert summary["sessions_in_run"] == 1
    landed = Path(summary["paths"]["landed"])
    assert json.loads(landed.read_text())["participant_id"] == patient.participant_id
    assert (Path(data_dirs.gold_uri).parent / "debug" / "sess-a.json").is_file()


def test_list_is_newest_first_and_baseline_spans_sessions(patient_client):
    post(patient_client, session_payload(n_reps=3, session_id="sess-1", captured_at="2026-10-23T14:00:00Z"))
    second = post(patient_client, session_payload(n_reps=2, session_id="sess-2",
                                                  captured_at="2026-10-24T14:00:00Z")).json()
    assert second["sessions_in_run"] == 2
    assert [s["session_id"] for s in patient_client.get("/api/sessions").json()] == ["sess-2", "sess-1"]


def test_everyone_sees_only_their_own_sessions(app, patient_client, patient, clinician, bearer, db,
                                              clinician_client):
    """Patients see their own; clinicians see only their own patients' (Ada is Lee's, Bo isn't)."""
    db.add(models.Patient(user_id=patient.id, clinician_id=clinician.id))
    db.flush()
    assign(db, patient.id, clinician.id)
    db.commit()
    post(patient_client, session_payload(session_id="sess-ada"))
    other = models.User(role="patient", first_name="Bo", cognito_sub="sub-bo", participant_id="pbo0000000000000")
    db.add(other)
    db.commit()
    introduce(db, other, "sit_to_stand")
    bo = TestClient(app, headers=bearer("sub-bo"))
    post(bo, session_payload(session_id="sess-bo"))
    assert [s["session_id"] for s in bo.get("/api/sessions").json()] == ["sess-bo"]
    assert [s["session_id"] for s in patient_client.get("/api/sessions").json()] == ["sess-ada"]
    assert [s["session_id"] for s in clinician_client.get("/api/sessions").json()] == ["sess-ada"]


def test_sessions_need_sign_in(client):
    assert client.get("/api/sessions").status_code == 401
    response = post(client, session_payload())
    assert response.status_code == 401
    assert response.json()["code"] == "signed_out"


def test_clinicians_cannot_upload(clinician_client):
    response = post(clinician_client, session_payload())
    assert response.status_code == 403
    assert response.json()["code"] == "wrong_role"


def test_duplicate_session_conflicts(patient_client):
    payload = session_payload(session_id="sess-dup")
    assert post(patient_client, payload).status_code == 200
    response = post(patient_client, payload)
    assert response.status_code == 409
    assert response.json()["stage"] == "land"


def test_invalid_payload_is_unprocessable(patient_client, patient, db):
    introduce(db, patient, "squat")  # past the baseline check, to reach the pipeline's own check
    payload = session_payload()
    payload["exercise_id"] = "squat"
    response = post(patient_client, payload)
    assert response.status_code == 422
    body = response.json()
    assert body["stage"] == "land" and "exercise_id" in body["error"] and body["landed"] is None


@pytest.mark.parametrize("body", [b"{not json", b"[1, 2]"], ids=["malformed", "not-an-object"])
def test_bad_json_is_unprocessable(patient_client, body):
    response = patient_client.post("/api/sessions", content=body)
    assert response.status_code == 422
    assert response.json()["stage"] == "land"


def test_empty_body_is_rejected(patient_client):
    response = patient_client.post("/api/sessions", content=b"")
    assert response.status_code == 413
    assert response.json() == {"error": f"body must be 1..{MAX_BODY_BYTES} bytes"}


def test_post_saves_a_row(patient_client, patient, db):
    summary = post(patient_client, session_payload(session_id="sess-row", captured_at="2026-10-23T14:00:00Z")).json()
    row = db.scalar(select(models.Session).where(models.Session.session_id == "sess-row"))
    assert row.participant_id == patient.participant_id and row.exercise_id == "sit_to_stand"
    assert row.captured_at.year == 2026 and row.status == "processed"
    assert row.landed_path == summary["paths"]["landed"]
    assert row.summary == summary


def test_sessions_survive_a_restart(settings, data_dirs, engine, patient, bearer):
    """A new app (like restarting uvicorn) still lists earlier uploads, in the same shape."""
    headers = bearer(patient.cognito_sub)
    first = TestClient(create_app(settings, SessionProcessor(data_dirs), engine), headers=headers)
    posted = post(first, session_payload(session_id="sess-keep")).json()
    restarted = TestClient(create_app(settings, SessionProcessor(data_dirs), engine), headers=headers)
    assert restarted.get("/api/sessions").json() == [posted]


def test_failed_uploads_are_not_saved(patient_client, patient, db):
    introduce(db, patient, "squat")  # past the baseline check, to reach the pipeline's own check
    payload = session_payload()
    payload["exercise_id"] = "squat"
    assert post(patient_client, payload).status_code == 422
    assert db.scalars(select(models.Session)).all() == []


def test_session_already_in_database_conflicts(settings, engine, tmp_path, patient_client, patient, bearer):
    """Same session_id landed somewhere else (e.g. another data folder): the database still refuses it."""
    payload = session_payload(session_id="sess-twice")
    assert post(patient_client, payload).status_code == 200
    elsewhere = FrontendConfig(*(str(tmp_path / "other" / part) for part in ("landing", "silver", "gold")))
    other_app = TestClient(create_app(settings, SessionProcessor(elsewhere), engine), headers=bearer(patient.cognito_sub))
    response = post(other_app, payload)
    assert response.status_code == 409
    assert response.json() == {"error": "session sess-twice was already uploaded", "stage": "save"}
