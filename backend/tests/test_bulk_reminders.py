"""Bulk reminders: a clinician picks patients, sees who'll be skipped and why, then sends."""

from datetime import time, timedelta

import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.notify import OffSender
from backend.app.reminders import send_reminders

from .conftest import introduce, make_clinician, assign
from .test_reminders import NOW, TODAY, FakeSender, clock  # noqa: F401 (clock is a fixture)

pytestmark = pytest.mark.usefixtures("hold_exercise")  # balance_hold: see conftest

PLAN = [dict(exercise_id="arm_abduction", position=0, target_reps=10, minutes=2),
        dict(exercise_id="balance_hold", position=1, target_seconds=10, minutes=3)]


@pytest.fixture
def make_patient(db, clinician):
    """make_patient(name, reminder=("sms", "+14165550142") or None, status="active", plan=True, clinician=...)"""
    def make(name, reminder=("sms", "+14165550142"), status="active", plan=True, owner=None):
        user = models.User(role="patient", first_name=name, cognito_sub=f"sub-{name}",
                           participant_id=models.new_participant_id())
        db.add(user)
        db.flush()
        channel, destination = reminder or (None, None)
        db.add(models.Patient(user_id=user.id, clinician_id=(owner or clinician).id, status=status,
                              reminder_time=time(9) if reminder else None, reminder_channel=channel,
                              reminder_destination=destination))
        db.flush()
        assign(db, user.id, (owner or clinician).id)
        if plan:
            db.add_all(models.PlanItem(patient_id=user.id, start_date=TODAY - timedelta(days=3), **item) for item in PLAN)
        db.commit()
        introduce(db, user, "arm_abduction", "balance_hold")
        return user
    return make


@pytest.fixture
def sender(app):
    app.state.sender = FakeSender()
    return app.state.sender


def ids(*users):
    return {"patientIds": [str(u.id) for u in users]}


def test_preview_says_who_gets_one_and_who_is_skipped_and_sends_nothing(clinician_client, make_patient, sender, db, clock):
    ada = make_patient("Ada")
    bea = make_patient("Bea", reminder=("email", "bea@example.com"))
    cal = make_patient("Cal", reminder=None)
    dot = make_patient("Dot", status="paused")
    eve = make_patient("Eve", status="discharged")
    fay = make_patient("Fay", plan=False)
    preview = clinician_client.post("/api/reminders/bulk/preview", json=ids(ada, bea, cal, dot, eve, fay, ada))
    assert preview.status_code == 200
    body = preview.json()
    assert body["notifyMode"] == "fake"
    assert body["willSend"] == [
        {"id": str(ada.id), "firstName": "Ada", "channel": "sms", "exercises": 2, "minutes": 5},
        {"id": str(bea.id), "firstName": "Bea", "channel": "email", "exercises": 2, "minutes": 5}]
    assert [(s["firstName"], s["reason"]) for s in body["skipped"]] == [
        ("Cal", "no_reminder"), ("Dot", "paused"), ("Eve", "discharged"), ("Fay", "nothing_today")]
    assert sender.sent == []
    assert "destination" not in str(body) and "+1416" not in str(body)  # where it goes stays with the patient


def test_send_uses_each_patients_own_channel_and_is_audited(clinician_client, make_patient, sender, db, clinician, clock):
    ada = make_patient("Ada")
    bea = make_patient("Bea", reminder=("email", "bea@example.com"))
    cal = make_patient("Cal", reminder=None)
    sent = clinician_client.post("/api/reminders/bulk", json=ids(ada, bea, cal)).json()
    assert sent["counts"] == {"sent": 2, "failed": 0, "not_sent": 0, "skipped": 1}
    assert [(r["firstName"], r["channel"], r["outcome"]) for r in sent["results"]] == [
        ("Ada", "sms", "sent"), ("Bea", "email", "sent")]
    assert sent["skipped"] == [{"id": str(cal.id), "firstName": "Cal", "reason": "no_reminder"}]
    assert sender.sent == [
        ("sms", "+14165550142", None, "MoveMint: Hello Ada. Your 2 exercises for today are ready, about 5 minutes."),
        ("email", "bea@example.com", "Your 2 exercises for today", sender.sent[1][3])]
    events = list(db.scalars(select(models.AuditEvent).where(models.AuditEvent.action == "reminder.sent")
                             .order_by(models.AuditEvent.id)))
    assert [(e.patient_id, e.actor_id, e.detail) for e in events] == [
        (ada.id, clinician.id, {"channel": "sms", "outcome": "sent", "bulk": True}),
        (bea.id, clinician.id, {"channel": "email", "outcome": "sent", "bulk": True})]


def test_once_a_day_the_daily_reminder_doesnt_follow_and_tomorrow_works(clinician_client, make_patient, sender, db, clock):
    ada = make_patient("Ada")
    assert clinician_client.post("/api/reminders/bulk", json=ids(ada)).json()["counts"]["sent"] == 1
    again = clinician_client.post("/api/reminders/bulk", json=ids(ada)).json()
    assert again["counts"]["sent"] == 0 and again["skipped"][0]["reason"] == "reminded_today"
    daily = FakeSender()
    assert send_reminders(db, daily, NOW)["sent"] == 0 and daily.sent == []  # 9:05, her time: already reminded
    assert send_reminders(db, daily, NOW + timedelta(days=1))["sent"] == 1


def test_a_daily_reminder_already_sent_counts_too(clinician_client, make_patient, db, sender, clock):
    ada = make_patient("Ada")
    send_reminders(db, FakeSender(), NOW)
    preview = clinician_client.post("/api/reminders/bulk/preview", json=ids(ada)).json()
    assert preview["willSend"] == [] and preview["skipped"][0]["reason"] == "reminded_today"


def test_failures_are_reported_audited_and_can_be_tried_again(clinician_client, make_patient, app, db, clock):
    ada = make_patient("Ada")
    app.state.sender = FakeSender(fail=True)
    failed = clinician_client.post("/api/reminders/bulk", json=ids(ada)).json()
    assert failed["results"][0]["outcome"] == "failed" and failed["counts"]["failed"] == 1
    assert db.scalar(select(models.AuditEvent.detail).where(models.AuditEvent.action == "reminder.sent"))["outcome"] == "failed"
    app.state.sender = FakeSender()
    assert clinician_client.post("/api/reminders/bulk", json=ids(ada)).json()["counts"]["sent"] == 1


def test_with_sending_off_nothing_goes_out_and_the_clinician_is_told(clinician_client, make_patient, app, db, clock):
    ada = make_patient("Ada")
    app.state.sender = OffSender(sms_enabled=True)
    assert clinician_client.post("/api/reminders/bulk/preview", json=ids(ada)).json()["notifyMode"] == "off"
    off = clinician_client.post("/api/reminders/bulk", json=ids(ada)).json()
    assert off["notifyMode"] == "off" and off["results"][0]["outcome"] == "not_sent"
    assert db.get(models.Patient, ada.id).reminder_last_sent_on is None  # not counted as today's


def test_someone_elses_patient_is_skipped_without_a_name(clinician_client, make_patient, sender, db, clock):
    kim = make_clinician(db, "Kim", "sub-kim")
    db.add(kim)
    db.commit()
    theirs = make_patient("Zed", owner=kim)
    body = clinician_client.post("/api/reminders/bulk", json=ids(theirs)).json()
    assert body["skipped"] == [{"id": str(theirs.id), "firstName": None, "reason": "not_found"}]
    assert sender.sent == []


def test_with_texts_off_a_text_reminder_is_skipped(clinician_client, make_patient, sender, clock):
    sender.sms_enabled = False
    ada = make_patient("Ada")
    bea = make_patient("Bea", reminder=("email", "bea@example.com"))
    body = clinician_client.post("/api/reminders/bulk", json=ids(ada, bea)).json()
    assert [r["firstName"] for r in body["results"]] == ["Bea"]
    assert body["skipped"] == [{"id": str(ada.id), "firstName": "Ada", "reason": "sms_disabled"}]
    assert [s[0] for s in sender.sent] == ["email"]


@pytest.mark.parametrize("body", [{}, {"patientIds": []}, {"patientIds": ["not-a-uuid"]}])
def test_bad_requests(clinician_client, body):
    assert clinician_client.post("/api/reminders/bulk", json=body).status_code == 422


def test_clinicians_only(patient_client, make_patient, clock):
    ada = make_patient("Ada")
    assert patient_client.post("/api/reminders/bulk", json=ids(ada)).status_code == 403
