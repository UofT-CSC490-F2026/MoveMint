"""Clinicians choose where their patients' "I feel unwell" alerts are emailed."""

from sqlalchemy import select

from backend.app import models


def test_starts_empty_then_saved_lower_cased(clinician_client, clinician, db):
    assert clinician_client.get("/api/me/alert-email").json() == {"email": None}
    saved = clinician_client.put("/api/me/alert-email", json={"email": "  Lee@Clinic.CA "})
    assert saved.status_code == 200
    assert saved.json() == {"email": "lee@clinic.ca"}
    assert clinician_client.get("/api/me/alert-email").json() == {"email": "lee@clinic.ca"}
    db.refresh(clinician)
    assert clinician.alert_email == "lee@clinic.ca"  # what notify.py sends to


def test_each_change_is_audited_with_both_addresses(clinician_client, clinician, db):
    clinician.alert_email = "old@clinic.ca"
    db.commit()
    clinician_client.put("/api/me/alert-email", json={"email": "new@clinic.ca"})
    clinician_client.put("/api/me/alert-email", json={"email": "NEW@clinic.ca"})  # same inbox: no change
    events = db.scalars(select(models.AuditEvent).where(models.AuditEvent.action == "alert_email.changed")).all()
    assert len(events) == 1
    event = events[0]
    assert (event.actor_id, event.actor_role, event.patient_id) == (clinician.id, "clinician", None)
    assert event.detail == {"previous": "old@clinic.ca", "email": "new@clinic.ca"}


def test_a_bad_address_is_refused_in_plain_words(clinician_client, clinician, db):
    for email in ["", "lee", "lee@clinic", "lee @clinic.ca", "a" * 250 + "@x.ca"]:
        answer = clinician_client.put("/api/me/alert-email", json={"email": email})
        assert answer.status_code == 422, email
    answer = clinician_client.put("/api/me/alert-email", json={"email": "lee@clinic"})
    assert answer.json()["code"] == "invalid_email"
    assert answer.json()["error"].startswith("That doesn't look like an email address")
    assert clinician_client.put("/api/me/alert-email", json={}).status_code == 422
    assert clinician_client.put("/api/me/alert-email", json={"email": "a@b.ca", "extra": 1}).status_code == 422
    db.refresh(clinician)
    assert clinician.alert_email is None


def test_patients_cant_read_or_change_it(patient_client):
    for answer in [patient_client.get("/api/me/alert-email"),
                   patient_client.put("/api/me/alert-email", json={"email": "me@example.com"})]:
        assert answer.status_code == 403
        assert answer.json()["code"] == "wrong_role"


def test_needs_sign_in(client):
    assert client.get("/api/me/alert-email").status_code == 401
    assert client.put("/api/me/alert-email", json={"email": "a@b.ca"}).status_code == 401
