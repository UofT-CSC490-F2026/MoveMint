"""Today says when the care team changed the plan (for a week after the change starts)."""

from datetime import date, datetime, timedelta, timezone

import pytest

from backend.app import models
from backend.app.core import clock as app_clock
from .conftest import assign

NOW = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)  # Thursday 26 November, 10:00 in Toronto
TODAY = date(2026, 11, 26)


@pytest.fixture
def ada(db, patient, clinician, monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)
    db.add(models.Patient(user_id=patient.id, clinician_id=clinician.id))
    db.flush()
    assign(db, patient.id, clinician.id)
    db.commit()
    return patient


def change(db, user, clinician, start, created=NOW):
    row = models.PlanChange(patient_id=user.id, author_id=clinician.id if clinician else None, start_date=start,
                            items=[], created_at=created)
    db.add(row)
    db.commit()
    return row


def notice(client):
    return client.get("/api/today").json()["planChange"]


def test_none_without_a_change(patient_client, ada):
    assert notice(patient_client) is None


def test_the_first_plan_then_an_update(patient_client, ada, clinician, db):
    first = change(db, ada, clinician, TODAY - timedelta(days=10), NOW - timedelta(days=10))
    assert notice(patient_client) is None  # set up more than a week ago
    update = change(db, ada, clinician, TODAY - timedelta(days=2), NOW - timedelta(days=2))
    assert notice(patient_client) == {"id": update.id, "startDate": "2026-11-24",
                                      "changedAt": (NOW - timedelta(days=2)).isoformat(), "by": {"firstName": "Lee"},
                                      "first": False}
    assert first.id < update.id


def test_a_first_plan_says_so(patient_client, ada, clinician, db):
    row = change(db, ada, clinician, TODAY)
    assert notice(patient_client) | {"first": True, "id": row.id} == notice(patient_client)


def test_a_change_starting_later_waits_until_it_starts(patient_client, ada, clinician, db, monkeypatch):
    change(db, ada, clinician, TODAY - timedelta(days=20), NOW - timedelta(days=20))
    later = change(db, ada, clinician, TODAY + timedelta(days=3))
    assert notice(patient_client) is None
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW + timedelta(days=3))
    assert notice(patient_client)["id"] == later.id


def test_a_former_clinician_is_just_the_care_team(patient_client, ada, db):
    change(db, ada, None, TODAY)
    assert notice(patient_client)["by"] is None
