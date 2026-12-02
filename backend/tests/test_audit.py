"""The audit log: clinicians' views of a patient and every change are recorded, readable by the patient's
clinician and by the patient, and kept even after accounts are deleted."""

from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.core import clock as app_clock
from .conftest import assign, make_clinician
from backend.app.admin import create_clinic
from backend.app.notify import OffSender
from backend.app.audit import ACTIONS, record

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
TODAY = date(2026, 11, 23)


@pytest.fixture
def clock(monkeypatch):
    state = {"now": NOW}
    monkeypatch.setattr(app_clock, "utcnow", lambda: state["now"])
    return state


@pytest.fixture
def ada(db, patient, clinician):
    db.add(models.Patient(user_id=patient.id, clinician_id=clinician.id))
    db.flush()
    assign(db, patient.id, clinician.id)
    db.add(models.PlanItem(patient_id=patient.id, exercise_id="arm_abduction", position=0, target_reps=10, minutes=2,
                           start_date=TODAY - timedelta(days=3)))
    db.commit()
    return patient


def actions(db, patient_id=None):
    query = select(models.AuditEvent.action).order_by(models.AuditEvent.id)
    if patient_id is not None:
        query = query.where(models.AuditEvent.patient_id == patient_id)
    return list(db.scalars(query))


@pytest.mark.usefixtures("hold_exercise")  # arm_abduction is a camera exercise; balance_hold is approved in person
def test_clinician_views_and_changes_are_recorded(clinician_client, ada, db, clock):
    clinician_client.get("/api/patients")
    clinician_client.get(f"/api/patients/{ada.id}")
    clinician_client.get(f"/api/patients/{ada.id}/notes")
    clinician_client.post(f"/api/patients/{ada.id}/notes", json={"body": "Doing well"})
    clinician_client.get(f"/api/patients/{ada.id}/plan/history")
    clinician_client.put(f"/api/patients/{ada.id}/plan",
                         json={"items": [{"exerciseId": "arm_abduction", "target": {"reps": 12}, "minutes": 2}]})
    clinician_client.get(f"/api/patients/{ada.id}/baselines")
    response = clinician_client.post(f"/api/patients/{ada.id}/baselines", json={"exerciseId": "balance_hold"})
    assert response.status_code == 201, response.text
    assert actions(db) == ["patients.listed", "patient.viewed", "notes.viewed", "note.added", "plan_history.viewed",
                           "plan.changed", "baselines.viewed", "baseline.approved"]
    approved = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "baseline.approved"))
    assert approved.detail == {"exerciseId": "balance_hold", "method": "in_person", "sessionId": None}
    assert approved.actor_role == "clinician" and approved.patient_id == ada.id
    assert approved.at.replace(tzinfo=timezone.utc) == NOW


def test_patient_changes_are_recorded_but_not_their_own_reading(patient_client, ada, db, clock):
    patient_client.get("/api/today")
    patient_client.get("/api/me/progress")
    patient_client.put("/api/me/emergency-contact", json={"name": "Dan", "phone": "416-555-0142"})
    patient_client.put("/api/me/timezone", json={"timezone": "America/Vancouver"})
    patient_client.post("/api/alerts/unwell", json={})
    patient_client.delete("/api/me/emergency-contact")
    assert actions(db) == ["contact.changed", "timezone.changed", "unwell.reported", "contact.removed"]


def test_acknowledging_twice_is_recorded_once(clinician_client, patient_client, ada, db, clock):
    report = patient_client.post("/api/alerts/unwell", json={}).json()
    for _ in range(2):
        clinician_client.post(f"/api/patients/{ada.id}/unwell-reports/{report['id']}/acknowledge")
    assert actions(db).count("unwell.acknowledged") == 1


def test_the_clinician_reads_a_patients_history_newest_first(clinician_client, ada, db, clock):
    clinician_client.get(f"/api/patients/{ada.id}")
    clock["now"] = NOW + timedelta(minutes=5)
    clinician_client.post(f"/api/patients/{ada.id}/notes", json={"body": "Called her"})
    clock["now"] = NOW + timedelta(minutes=10)
    history = clinician_client.get(f"/api/patients/{ada.id}/audit").json()
    assert [e["action"] for e in history] == ["audit.viewed", "note.added", "patient.viewed"]
    assert history[1] == {"id": history[1]["id"], "at": "2026-11-23T15:05:00+00:00", "action": "note.added",
                          "what": "Added a note", "actor": {"id": history[1]["actor"]["id"], "role": "clinician",
                                                            "firstName": "Lee"},
                          "detail": {"noteId": history[1]["detail"]["noteId"]}}


def test_patients_see_who_looked_at_their_information(clinician_client, patient_client, ada, clock):
    clinician_client.get(f"/api/patients/{ada.id}")
    mine = patient_client.get("/api/me/audit").json()
    assert [(e["what"], e["actor"]["firstName"]) for e in mine] == [("Opened the patient's page", "Lee")]


def test_only_the_patients_own_clinician_can_read_it(app, ada, bearer, db, patient_client):
    make_clinician(db, "Kim", "sub-kim")
    db.commit()
    assert TestClient(app, headers=bearer("sub-kim")).get(f"/api/patients/{ada.id}/audit").status_code == 404
    assert patient_client.get(f"/api/patients/{ada.id}/audit").status_code == 403
    assert actions(db) == []  # a refused look isn't someone's access


def test_the_record_outlives_the_people_in_it(clinician_client, clinician, ada, db, clock):
    clinician_client.get(f"/api/patients/{ada.id}")
    db.delete(db.get(models.User, clinician.id))
    db.commit()
    event = db.scalar(select(models.AuditEvent))
    assert event.actor_id is not None and event.patient_id == ada.id


def test_sign_up_codes_admin_and_sessions_are_recorded(app, clinician_client, db, make_token, clock):
    code = clinician_client.post("/api/referral-codes", json={}).json()["code"]
    client = TestClient(app, headers={"Authorization": f"Bearer {make_token('sub-new')}"})
    assert client.post("/api/patients", json={"referral_code": code, "first_name": "Bea", "birth_year": 1950}).status_code == 201
    other = clinician_client.post("/api/referral-codes", json={}).json()["code"]
    clinician_client.post(f"/api/referral-codes/{other}/expire")
    clinician_client.get("/api/sessions")
    create_clinic(db, "Birch Clinic", "Sam", "sam@birch.example", OffSender(), "https://movemint.example")
    assert actions(db) == ["code.created", "account.created", "code.created", "code.expired", "sessions.listed",
                           "clinic.created", "clinician.invited"]
    assert db.scalars(select(models.AuditEvent.actor_role)).all()[-2:] == ["system", "system"]


def test_every_action_has_words_and_unknown_ones_are_refused(db):
    assert all(words and words[0].isupper() for words in ACTIONS.values())
    with pytest.raises(ValueError, match="Unknown audit action"):
        record(db, None, "patient.peeked")
