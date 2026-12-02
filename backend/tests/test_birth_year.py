"""Year of birth at sign-up, and the age clinicians see."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.core import clock as app_clock
from .conftest import assign, make_clinician, clinic_of
from backend.app.models import Patient, ReferralCode, User

NOW = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def code(db, clinician):
    db.add(ReferralCode(code="YEAR2345", clinician_id=clinician.id, clinic_id=clinic_of(db, clinician), expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    db.commit()


def join(client, bearer, **body):
    return client.post("/api/patients", json={"referral_code": "YEAR2345", "first_name": "Ida", **body},
                       headers=bearer("sub-ida"))


def test_saved_at_sign_up_and_shown_to_the_clinician_as_an_age(client, bearer, code, db, clinician_client, monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)
    assert join(client, bearer, birth_year=1948).status_code == 201
    user = db.scalar(select(User).where(User.cognito_sub == "sub-ida"))
    assert db.get(Patient, user.id).birth_year == 1948
    listed = clinician_client.get("/api/patients").json()["patients"][0]
    assert (listed["birthYear"], listed["age"]) == (1948, 78)
    detail = clinician_client.get(f"/api/patients/{user.id}").json()["patient"]
    assert (detail["birthYear"], detail["age"]) == (1948, 78)
    exported = TestClient(clinician_client.app, headers=bearer("sub-ida")).get("/api/me/export").json()
    assert exported["account"]["birthYear"] == 1948


@pytest.mark.parametrize("year, code_, words", [
    (datetime.now(timezone.utc).year - 10, "invalid_birth_year", "MoveMint is for adults"),
    (datetime.now(timezone.utc).year - 121, "invalid_birth_year", "Check the year you were born"),
])
def test_unlikely_years_are_refused_in_plain_words(client, bearer, code, db, year, code_, words):
    response = join(client, bearer, birth_year=year)
    assert response.status_code == 400 and response.json()["code"] == code_
    assert response.json()["error"].startswith(words)
    assert db.scalar(select(User).where(User.cognito_sub == "sub-ida")) is None  # nothing made, code still unused


@pytest.mark.parametrize("body", [{}, {"birth_year": "1948x"}, {"birth_year": 1800}, {"birth_year": 19480}])
def test_it_is_required(client, bearer, code, body):
    assert join(client, bearer, **body).status_code == 422


def test_patients_from_before_have_none(clinician_client, clinician, db):
    user = User(role="patient", first_name="Old", cognito_sub="sub-old", participant_id="p-old")
    db.add(user)
    db.flush()
    db.add(Patient(user_id=user.id, clinician_id=clinician.id))
    db.flush()
    assign(db, user.id, clinician.id)
    db.commit()
    detail = clinician_client.get(f"/api/patients/{user.id}").json()["patient"]
    assert (detail["birthYear"], detail["age"]) == (None, None)


# ---------------------------------------------------------------------------------- changing it later

@pytest.fixture
def old_timer(db, clinician):
    """A patient who joined before the year of birth was asked."""
    user = User(role="patient", first_name="Olive", cognito_sub="sub-olive", participant_id="p-olive")
    db.add(user)
    db.flush()
    db.add(Patient(user_id=user.id, clinician_id=clinician.id))
    db.flush()
    assign(db, user.id, clinician.id)
    db.commit()
    return user


def test_a_patient_adds_their_own_and_it_is_audited(app, old_timer, bearer, db, clinician_client, monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)
    olive = TestClient(app, headers=bearer("sub-olive"))
    assert olive.get("/api/me/birth-year").json() == {"birthYear": None, "age": None}
    assert olive.put("/api/me/birth-year", json={"birthYear": 1950}).json() == {"birthYear": 1950, "age": 76}
    assert olive.get("/api/me/birth-year").json() == {"birthYear": 1950, "age": 76}
    assert clinician_client.get(f"/api/patients/{old_timer.id}").json()["patient"]["age"] == 76
    event = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "birth_year.changed"))
    assert (event.actor_role, event.patient_id, event.detail) == ("patient", old_timer.id,
                                                                  {"previous": None, "birthYear": 1950})
    olive.put("/api/me/birth-year", json={"birthYear": 1950})  # the same: nothing new recorded
    assert len(db.scalars(select(models.AuditEvent).where(models.AuditEvent.action == "birth_year.changed")).all()) == 1


def test_their_clinician_can_add_or_fix_it(clinician_client, old_timer, db, monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)
    saved = clinician_client.put(f"/api/patients/{old_timer.id}/birth-year", json={"birthYear": 1944})
    assert saved.status_code == 200 and saved.json() == {"birthYear": 1944, "age": 82}
    assert db.get(Patient, old_timer.id).birth_year == 1944
    event = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "birth_year.changed"))
    assert event.actor_role == "clinician" and event.patient_id == old_timer.id
    bad = clinician_client.put(f"/api/patients/{old_timer.id}/birth-year", json={"birthYear": NOW.year - 5})
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_birth_year"
    assert clinician_client.put(f"/api/patients/{old_timer.id}/birth-year", json={}).status_code == 422


def test_only_their_own_clinician_and_never_another_patient(app, old_timer, bearer, db):
    make_clinician(db, "Kim", "sub-kim")
    db.commit()
    kim = TestClient(app, headers=bearer("sub-kim"))
    assert kim.put(f"/api/patients/{old_timer.id}/birth-year", json={"birthYear": 1950}).status_code == 404
    olive = TestClient(app, headers=bearer("sub-olive"))
    assert olive.put(f"/api/patients/{old_timer.id}/birth-year", json={"birthYear": 1950}).status_code == 403
    assert TestClient(app).put("/api/me/birth-year", json={"birthYear": 1950}).status_code == 401
