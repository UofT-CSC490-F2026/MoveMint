"""Pause, resume and discharge; moving a patient to another clinician; a patient's export and deletion."""

from datetime import date, datetime, timedelta, timezone
import json

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from data_pipeline.tests.frontend_fixtures import session_payload
from backend.app import models
from backend.app.core import clock as app_clock

from .conftest import introduce, assign, make_clinician

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
TODAY = date(2026, 11, 23)
RESULT = {"exerciseId": "arm_abduction", "kind": "reps", "mode": "manual", "sides": [{"reps": 10}], "planIndex": 0}


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)


@pytest.fixture
def ada(db, patient, clinician):
    db.add(models.Patient(user_id=patient.id, clinician_id=clinician.id, emergency_contact_name="Dan",
                          emergency_contact_phone="416-555-0142"))
    db.flush()
    assign(db, patient.id, clinician.id)
    db.add(models.PlanItem(patient_id=patient.id, exercise_id="arm_abduction", position=0, target_reps=10, minutes=2,
                           start_date=TODAY - timedelta(days=3)))
    db.commit()
    introduce(db, patient, "arm_abduction", "sit_to_stand")
    return patient


# ---------------------------------------------------------------------------------------- pause / discharge

def test_paused_patients_see_why_and_cant_exercise_but_can_report_unwell(clinician_client, patient_client, ada, clock):
    paused = clinician_client.post(f"/api/patients/{ada.id}/pause", json={"reason": "Hospital stay"})
    assert paused.json() == {"status": "paused", "statusChangedAt": "2026-11-23T15:00:00+00:00",
                             "statusReason": "Hospital stay"}
    today = patient_client.get("/api/today").json()
    assert today["plan"] == [] and today["programme"]["status"] == "paused"
    assert "paused" in today["programme"]["message"]
    refused = patient_client.post("/api/results", json=RESULT)
    assert refused.status_code == 403 and refused.json()["code"] == "programme_paused"
    upload = patient_client.post("/api/sessions", content=json.dumps(session_payload()),
                                 headers={"Content-Type": "application/json"})
    assert upload.status_code == 403
    assert patient_client.post("/api/alerts/unwell", json={}).status_code == 201

    clinician_client.post(f"/api/patients/{ada.id}/resume")
    assert patient_client.get("/api/today").json()["plan"][0]["status"] == "next"
    assert patient_client.post("/api/results", json=RESULT).status_code == 201


def test_discharged_patients_go_to_the_bottom_without_flags_unless_unwell(clinician_client, patient_client, ada, db,
                                                                          clinician, clock):
    other = models.User(role="patient", first_name="Zed", cognito_sub="sub-zed", participant_id="pzed000000000000")
    db.add(other)
    db.flush()
    db.add(models.Patient(user_id=other.id, clinician_id=clinician.id))
    db.flush()
    assign(db, other.id, clinician.id)
    db.commit()
    clinician_client.post(f"/api/patients/{ada.id}/discharge", json={"reason": "Goals met"})
    listed = clinician_client.get("/api/patients").json()["patients"]
    assert [(p["firstName"], p["status"], p["reasons"]) for p in listed] == [
        ("Zed", "active", ["no_plan", "new"]), ("Ada", "discharged", [])]  # just joined: "new"
    patient_client.post("/api/alerts/unwell", json={})
    listed = clinician_client.get("/api/patients").json()["patients"]
    assert listed[0]["firstName"] == "Ada" and listed[0]["reasons"] == ["unwell"]
    detail = clinician_client.get(f"/api/patients/{ada.id}").json()
    assert detail["patient"]["status"] == "discharged" and detail["patient"]["statusReason"] == "Goals met"


def test_only_their_own_clinician(app, ada, bearer, db):
    make_clinician(db, "Kim", "sub-kim")
    db.commit()
    kim = TestClient(app, headers=bearer("sub-kim"))
    for action in ("pause", "resume", "discharge"):
        assert kim.post(f"/api/patients/{ada.id}/{action}").status_code == 404


# --------------------------------------------------------------------------------------------------- transfer

def test_moving_a_patient_to_another_clinician(app, clinician_client, ada, db, bearer, clock):
    kim = make_clinician(db, "Kim", "sub-kim")
    db.add(kim)
    db.commit()
    colleagues = clinician_client.get("/api/clinicians").json()
    assert colleagues == [{"id": str(kim.id), "firstName": "Kim"}]
    moved = clinician_client.post(f"/api/patients/{ada.id}/transfer", json={"clinicianId": str(kim.id)})
    assert moved.json() == {"patientId": str(ada.id), "clinician": {"id": str(kim.id), "firstName": "Kim"}}
    assert clinician_client.get(f"/api/patients/{ada.id}").status_code == 404  # Lee no longer sees her
    assert TestClient(app, headers=bearer("sub-kim")).get(f"/api/patients/{ada.id}").status_code == 200
    event = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "patient.transferred"))
    assert event.detail["toClinicianId"] == str(kim.id)


@pytest.mark.parametrize("target", ["patient", "self", "nobody"])
def test_moving_needs_another_clinician(clinician_client, clinician, ada, target):
    ids = {"patient": ada.id, "self": clinician.id, "nobody": "00000000-0000-4000-8000-000000000099"}
    response = clinician_client.post(f"/api/patients/{ada.id}/transfer", json={"clinicianId": str(ids[target])})
    assert response.status_code == 400


# ------------------------------------------------------------------------------------------ export / delete

def test_a_patient_downloads_everything(clinician_client, patient_client, ada, clock):
    patient_client.post("/api/results", json=RESULT)
    patient_client.post("/api/alerts/unwell", json={"note": "dizzy"})
    clinician_client.post(f"/api/patients/{ada.id}/notes", json={"body": "Good progress"})
    data = patient_client.get("/api/me/export").json()
    assert set(data) == {"exportedAt", "account", "emergencyContact", "reminder", "plan", "results", "unwellReports",
                         "baselines", "cameraSessions", "clinicianNotes", "planChanges", "accessHistory"}
    assert data["account"]["clinician"]["firstName"] == "Lee" and data["account"]["status"] == "active"
    assert data["results"][0]["exerciseId"] == "arm_abduction"
    assert data["unwellReports"][0]["details"]["note"] == "dizzy"
    assert data["clinicianNotes"] == [{"body": "Good progress", "createdAt": "2026-11-23T15:00:00+00:00"}]
    assert data["accessHistory"][0]["action"] == "data.exported"


def test_a_patient_deletes_their_account_and_the_audit_log_stays(clinician_client, patient_client, ada, db, clock):
    ada_id = ada.id  # the row is gone afterwards
    patient_client.post("/api/results", json=RESULT)
    patient_client.post("/api/alerts/unwell", json={})
    patient_client.post("/api/sessions", content=json.dumps(session_payload(session_id="s-1")),
                        headers={"Content-Type": "application/json"})
    clinician_client.post(f"/api/patients/{ada.id}/notes", json={"body": "x"})
    assert patient_client.request("DELETE", "/api/me", json={}).status_code == 422  # must say DELETE
    response = patient_client.request("DELETE", "/api/me", json={"confirm": "DELETE"})
    assert response.status_code == 200 and response.json() == {"deleted": True}
    db.expire_all()
    for model in (models.User, models.Patient, models.PlanItem, models.ExerciseResult, models.UnwellReport,
                  models.Alert, models.Baseline, models.ClinicianNote, models.Session):
        column = {models.User: models.User.role == "patient"}.get(model, True)
        assert db.scalar(select(func.count()).select_from(model).where(column)) == 0, model.__name__
    actions = list(db.scalars(select(models.AuditEvent.action).where(models.AuditEvent.patient_id == ada_id)))
    assert "account.deleted" in actions and "note.added" in actions
    assert clinician_client.get(f"/api/patients/{ada_id}").status_code == 404
    assert patient_client.get("/api/me").status_code == 403  # the account is gone: must sign up again


def _stored(root):
    return sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.is_file())


def test_deleting_an_account_removes_their_recordings_from_storage(app, patient_client, ada, data_dirs, tmp_path):
    other = app.state.processor.process(json.dumps(session_payload(session_id="o-1", participant_id="someone-else")))
    assert other[0] == 200
    patient_client.post("/api/sessions", content=json.dumps(session_payload(session_id="s-1")),
                        headers={"Content-Type": "application/json"})
    patient_client.post("/api/sessions", content=json.dumps(session_payload(session_id="s-2", seed=1)),
                        headers={"Content-Type": "application/json"})
    assert any(ada.participant_id in path for path in _stored(tmp_path / "landing"))
    response = patient_client.request("DELETE", "/api/me", json={"confirm": "DELETE"})
    assert response.status_code == 200
    assert _stored(tmp_path / "landing") == ["someone-else/o-1.json"]
    # Only the other person's processing-cache entry and gold run are left (gold also keeps LATEST).
    for folder in (tmp_path / ".processing-cache", tmp_path / "gold"):
        assert len([path for path in folder.iterdir() if path.is_dir()]) == 1, folder.name
    assert sorted(path.name for path in (tmp_path / "debug").iterdir()) == ["o-1.json"]


def test_if_storage_cant_be_cleared_the_account_is_kept(app, patient_client, ada, db, monkeypatch):
    def broken(*args):
        raise OSError("S3 unavailable")
    monkeypatch.setattr(app.state.processor, "delete_participant", broken)
    response = patient_client.request("DELETE", "/api/me", json={"confirm": "DELETE"})
    assert response.status_code == 503 and response.json()["code"] == "storage_delete_failed"
    db.expire_all()
    assert db.get(models.User, ada.id) is not None
    assert patient_client.get("/api/me").status_code == 200
