"""Daily reminders: the patient picks a time and where to send it; one a day, only with something to do."""

from datetime import date, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.core import clock as app_clock
from backend.app.migrate import handler
from backend.app.notify import LogSender, OffSender, SendError
from backend.app.reminders import send_reminders

from .conftest import TEST_DATABASE_URL, introduce

pytestmark = pytest.mark.usefixtures("hold_exercise")  # balance_hold: see conftest

NOW = datetime(2026, 11, 23, 14, 5, tzinfo=timezone.utc)  # 9:05 in Toronto
TODAY = date(2026, 11, 23)


class FakeSender:
    mode = "fake"
    sms_enabled = True  # most of these tests text; texts_off below covers NOTIFY_SMS=off

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, message):
        if self.fail:
            raise SendError("down")
        self.sent.append((message.channel, message.destination, message.subject, message.body))
        return "sent"


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)


@pytest.fixture(autouse=True)
def texts_on(app):
    """The test app's sender (NOTIFY_MODE=off) as if NOTIFY_SMS=on, so text reminders can be chosen."""
    app.state.sender.sms_enabled = True


@pytest.fixture
def ada(db, patient):
    db.add(models.Patient(user_id=patient.id))
    db.add_all([models.PlanItem(patient_id=patient.id, exercise_id="arm_abduction", position=0, target_reps=10, minutes=2,
                                start_date=TODAY - timedelta(days=3)),
                models.PlanItem(patient_id=patient.id, exercise_id="balance_hold", position=1, target_seconds=10,
                                minutes=3, start_date=TODAY - timedelta(days=3))])
    db.commit()
    introduce(db, patient, "arm_abduction", "balance_hold")
    return patient


def remind_at(client, at="09:00", channel="sms", destination="(416) 555-0142"):
    return client.put("/api/me/reminder", json={"enabled": True, "time": at, "channel": channel,
                                                "destination": destination})


# ---------------------------------------------------------------------------------------------- settings

def test_set_read_and_turn_off(patient_client, ada, db):
    assert patient_client.get("/api/me/reminder").json() == {"enabled": False, "time": None, "channel": None,
                                                              "destination": None}
    saved = remind_at(patient_client)
    assert saved.status_code == 200
    assert saved.json() == {"enabled": True, "time": "09:00", "channel": "sms", "destination": "+14165550142"}
    off = patient_client.put("/api/me/reminder", json={"enabled": False}).json()
    assert off == {"enabled": False, "time": None, "channel": None, "destination": None}
    assert list(db.scalars(select(models.AuditEvent.action))) == ["reminder.changed", "reminder.changed"]


@pytest.mark.parametrize("body", [
    {"enabled": True, "time": "9am", "channel": "sms", "destination": "416-555-0142"},
    {"enabled": True, "time": "24:00", "channel": "sms", "destination": "416-555-0142"},
    {"enabled": True, "time": "09:00", "channel": "email", "destination": "not an email"},
    {"enabled": True, "time": "09:00", "channel": "sms", "destination": "555 0142 99"},
    {"enabled": True, "time": "09:00", "channel": "pigeon", "destination": "roof"},
    {"enabled": True, "time": "09:00"},
])
def test_bad_settings_are_refused(patient_client, ada, body):
    assert patient_client.put("/api/me/reminder", json=body).status_code == 422


def test_with_texts_off_a_text_reminder_cant_be_chosen(app, patient_client, ada):
    app.state.sender.sms_enabled = False
    refused = remind_at(patient_client)
    assert refused.status_code == 422 and refused.json()["code"] == "sms_disabled"
    assert remind_at(patient_client, channel="email", destination="ada@example.com").status_code == 200


# ----------------------------------------------------------------------------------------------- sending

def test_with_texts_off_a_saved_text_reminder_is_skipped_not_deleted(patient_client, ada, db, clock):
    remind_at(patient_client)
    sender = FakeSender()
    sender.sms_enabled = False
    assert send_reminders(db, sender, NOW) == {"sent": 0, "skipped": 1, "failed": 0}
    assert sender.sent == []
    patient = db.get(models.Patient, ada.id)
    assert patient.reminder_channel == "sms" and patient.reminder_last_sent_on is None



def test_sent_once_at_their_time_with_whats_left_today(patient_client, ada, db, clock):
    remind_at(patient_client)
    sender = FakeSender()
    assert send_reminders(db, sender, NOW - timedelta(minutes=10)) == {"sent": 0, "skipped": 0, "failed": 0}  # 8:55
    assert send_reminders(db, sender, NOW) == {"sent": 1, "skipped": 0, "failed": 0}
    assert sender.sent == [("sms", "+14165550142", None,
                            "MoveMint: Hello Ada. Your 2 exercises for today are ready, about 5 minutes.")]
    assert send_reminders(db, sender, NOW + timedelta(minutes=15))["sent"] == 0  # once a day
    assert send_reminders(db, sender, NOW + timedelta(days=1))["sent"] == 1  # tomorrow again


def test_email_has_a_subject_and_says_how_to_stop(patient_client, ada, db, clock):
    remind_at(patient_client, channel="email", destination="ada@example.com")
    sender = FakeSender()
    send_reminders(db, sender, NOW)
    (channel, to, subject, body), = sender.sent
    assert (channel, to, subject) == ("email", "ada@example.com", "Your 2 exercises for today")
    assert "To stop these reminders, go to Help" in body


def test_only_whats_left_and_nothing_when_all_done_or_locked(patient_client, ada, db, clock):
    remind_at(patient_client)
    patient_client.post("/api/results", json={"exerciseId": "arm_abduction", "kind": "reps", "mode": "manual",
                                              "sides": [{"reps": 10}], "planIndex": 0})
    sender = FakeSender()
    send_reminders(db, sender, NOW)
    assert sender.sent[0][3].endswith("Your 1 exercise for today is ready, about 3 minutes.")
    # Tomorrow, with nothing introduced: no reminder for exercises that can't be done yet.
    for baseline in db.scalars(select(models.Baseline)):
        db.delete(baseline)
    db.commit()
    assert send_reminders(db, sender, NOW + timedelta(days=1)) == {"sent": 0, "skipped": 1, "failed": 0}


def test_not_too_late_and_not_on_a_rest_day(patient_client, ada, db, clock):
    remind_at(patient_client)
    sender = FakeSender()
    assert send_reminders(db, sender, NOW + timedelta(hours=4))["sent"] == 0  # 13:05: the moment has passed
    for item in db.scalars(select(models.PlanItem)):
        item.end_date = TODAY  # nothing planned from tomorrow
    db.commit()
    assert send_reminders(db, sender, NOW + timedelta(days=1)) == {"sent": 0, "skipped": 1, "failed": 0}


def test_their_own_time_zone(patient_client, ada, db, clock):
    patient_client.put("/api/me/timezone", json={"timezone": "America/Vancouver"})  # 06:05 there
    remind_at(patient_client)
    sender = FakeSender()
    assert send_reminders(db, sender, NOW)["sent"] == 0
    assert send_reminders(db, sender, NOW + timedelta(hours=3))["sent"] == 1  # 09:05 in Vancouver


def test_a_failed_send_is_tried_again_and_off_mode_sends_nothing(patient_client, ada, db, clock):
    remind_at(patient_client)
    assert send_reminders(db, FakeSender(fail=True), NOW) == {"sent": 0, "skipped": 0, "failed": 1}
    assert send_reminders(db, OffSender(), NOW) == {"sent": 0, "skipped": 0, "failed": 0}
    assert send_reminders(db, FakeSender(), NOW + timedelta(minutes=15))["sent"] == 1


def test_send_reminders_command(patient_client, ada, db, clock):
    remind_at(patient_client, at=datetime.now(timezone.utc).astimezone().strftime("%H:%M"))
    patient = db.get(models.Patient, ada.id)
    now = datetime.now(timezone.utc)
    patient.timezone = "UTC"
    patient.reminder_time = time(now.hour, now.minute)
    db.commit()
    result = handler({"command": "send-reminders"}, environ={"DATABASE_URL": TEST_DATABASE_URL, "NOTIFY_MODE": "log"})
    assert result["ok"] and result["mode"] == "log" and result["sent"] + result["skipped"] == 1
