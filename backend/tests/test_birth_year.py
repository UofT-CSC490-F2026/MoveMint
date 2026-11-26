"""Year of birth at sign-up, and the age clinicians see."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models, patient_api
from backend.app.models import Patient, ReferralCode, User

NOW = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def code(db, clinician):
    db.add(ReferralCode(code="YEAR2345", clinician_id=clinician.id, expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    db.commit()


def join(client, bearer, **body):
    return client.post("/api/patients", json={"referral_code": "YEAR2345", "first_name": "Ida", **body},
                       headers=bearer("sub-ida"))


def test_saved_at_sign_up_and_shown_to_the_clinician_as_an_age(client, bearer, code, db, clinician_client, monkeypatch):
    monkeypatch.setattr(patient_api, "utcnow", lambda: NOW)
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
    db.commit()
    detail = clinician_client.get(f"/api/patients/{user.id}").json()["patient"]
    assert (detail["birthYear"], detail["age"]) == (None, None)
