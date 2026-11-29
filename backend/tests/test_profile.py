"""Name and time zone for patients and clinicians, and the clinician's zone in their alert emails."""

from datetime import datetime, timezone

from sqlalchemy import select

from backend.app import models
from .conftest import assign
from backend.app.notify import queue_unwell_alerts


def test_anyone_changes_their_name_tidied_and_audited(patient_client, clinician_client, patient, clinician, db):
    assert patient_client.put("/api/me/name", json={"firstName": "  Ada   Mae "}).json()["first_name"] == "Ada Mae"
    assert patient_client.get("/api/me").json()["first_name"] == "Ada Mae"
    assert clinician_client.put("/api/me/name", json={"firstName": "Leigh"}).json()["first_name"] == "Leigh"
    events = db.scalars(select(models.AuditEvent).where(models.AuditEvent.action == "name.changed")
                        .order_by(models.AuditEvent.id)).all()
    # The patient's is on their record (they and their care team see it); the clinician's on none.
    assert [(e.actor_role, e.patient_id, e.detail) for e in events] == [
        ("patient", patient.id, {"previous": "Ada", "firstName": "Ada Mae"}),
        ("clinician", None, {"previous": "Lee", "firstName": "Leigh"})]
    patient_client.put("/api/me/name", json={"firstName": "Ada Mae"})  # the same: nothing new
    assert len(db.scalars(select(models.AuditEvent).where(models.AuditEvent.action == "name.changed")).all()) == 2


def test_a_name_is_needed(patient_client, client):
    for body in ({"firstName": "   "}, {"firstName": ""}, {"firstName": "x" * 101}, {}, {"firstName": "A", "x": 1}):
        assert patient_client.put("/api/me/name", json=body).status_code == 422, body
    assert client.put("/api/me/name", json={"firstName": "A"}).status_code == 401


def test_patients_read_their_zone_here_too(patient_client):
    assert patient_client.get("/api/me/timezone").json() == {"timezone": "America/Toronto"}
    patient_client.put("/api/me/timezone", json={"timezone": "America/Halifax"})
    assert patient_client.get("/api/me/timezone").json() == {"timezone": "America/Halifax"}


def test_the_alert_email_tells_the_time_in_the_clinicians_zone(db, clinician, patient):
    db.add(models.Patient(user_id=patient.id, clinician_id=clinician.id, timezone="America/Toronto"))
    db.flush()
    assign(db, patient.id, clinician.id)
    clinician.alert_email = "lee@clinic.example"
    db.commit()

    def alert_text():
        report = models.UnwellReport(patient_id=patient.id, reported_at=datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc))
        db.add(report)
        db.flush()
        alert = next(a for a in queue_unwell_alerts(db, report, patient, db.get(models.Patient, patient.id))
                     if a.recipient == "clinician")
        db.rollback()
        return alert.body

    assert "at 10:00 a.m. on Thursday, November 26 (America/Toronto)" in alert_text()  # the patient's, by default
    clinician.timezone = "America/Regina"  # UTC-6 all year
    db.commit()
    assert "at 9:00 a.m. on Thursday, November 26 (America/Regina)" in alert_text()
