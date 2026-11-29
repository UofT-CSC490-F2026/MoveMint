""""I feel unwell" alerts: an email to the clinician, a text to the emergency contact if the patient
agreed, recorded in an outbox, sent straight away, retried if sending failed."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from backend.app import models, notify, patient_api
from backend.app.admin import add_clinician
from backend.app.config import Settings
from backend.app.migrate import handler
from backend.app.notify import AwsSender, SendError, retry_alerts, textable

from .conftest import TEST_DATABASE_URL

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)  # 10:00 a.m. in Toronto, Monday


class FakeSender:
    mode = "fake"

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, alert):
        if self.fail:
            raise SendError("Throttling: rate exceeded")
        self.sent.append((alert.channel, alert.destination, alert.subject, alert.body))
        return "sent"


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(patient_api, "utcnow", lambda: NOW)


@pytest.fixture
def sender(app):
    app.state.sender = FakeSender()
    return app.state.sender


@pytest.fixture
def ada(db, patient, clinician):
    """Lee's patient, with an emergency contact; Lee has an alert email."""
    clinician.alert_email = "lee@clinic.example"
    db.add(models.Patient(user_id=patient.id, clinician_id=clinician.id, emergency_contact_name="Daniel",
                          emergency_contact_phone="416-555-0142", emergency_contact_relationship="Son"))
    db.commit()
    return patient


def unwell(client, **body):
    return client.post("/api/alerts/unwell", json={"exerciseId": "sit_to_stand", **body})


def consent(client, yes=True):
    return client.put("/api/me/emergency-contact", json={"name": "Daniel", "phone": "416-555-0142",
                                                         "relationship": "Son", "textWhenUnwell": yes})


def test_possible_fall_is_distinct_and_retries_do_not_duplicate(patient_client, ada, sender, clock, db, clinician_client):
    body = {"eventId": "b2ab07a7-37b3-4afc-847e-2460212cf07a", "exerciseId": "sit_to_stand",
            "resolution": "unanswered", "notifyContact": True}
    first = patient_client.post("/api/alerts/fall", json=body)
    assert first.status_code == 201
    assert [a["to"] for a in first.json()["alerts"]] == ["clinician", "emergency_contact"]
    assert "possible fall" in sender.sent[0][2]
    assert "did not answer" in sender.sent[0][3]
    assert "unconfirmed" in sender.sent[1][3]
    second = patient_client.post("/api/alerts/fall", json=body)
    assert second.json()["id"] == first.json()["id"]
    assert len(sender.sent) == 2
    report = db.get(models.UnwellReport, first.json()["id"])
    assert report.details["kind"] == "suspected_fall"
    detail = clinician_client.get(f"/api/patients/{ada.id}").json()
    assert "possible_fall" in detail["reasons"]
    assert detail["unwellReports"][0]["details"]["resolution"] == "unanswered"
    listed = clinician_client.get("/api/patients").json()["patients"]
    assert "possible_fall" in next(p for p in listed if p["id"] == str(ada.id))["reasons"]
    acknowledged = clinician_client.post(f"/api/patients/{ada.id}/unwell-reports/{report.id}/acknowledge")
    assert acknowledged.status_code == 200
    assert "possible_fall" not in clinician_client.get(f"/api/patients/{ada.id}").json()["reasons"]


def test_fall_text_requires_session_opt_in_even_with_unwell_consent(patient_client, ada, sender):
    consent(patient_client)
    response = patient_client.post("/api/alerts/fall", json={
        "eventId": "e694d9f3-2ab2-4116-86e5-53417d7b542b", "resolution": "requested_help"})
    assert response.status_code == 201
    assert [a["to"] for a in response.json()["alerts"]] == ["clinician"]
    assert "asked for help" in sender.sent[0][3]


def test_fall_report_validates_event_and_resolution(patient_client, ada):
    assert patient_client.post("/api/alerts/fall", json={"eventId": "invalid", "resolution": "unanswered"}).status_code == 422
    assert patient_client.post("/api/alerts/fall", json={
        "eventId": "e694d9f3-2ab2-4116-86e5-53417d7b542b", "resolution": "okay"}).status_code == 422


# --------------------------------------------------------------------------------------------- who is told

def test_the_clinician_is_emailed_what_was_reported(patient_client, ada, sender, clock):
    response = unwell(patient_client, note="dizzy when I stood up")
    assert response.status_code == 201
    body = response.json()
    assert body["alertSent"] is True
    assert body["alerts"] == [{"to": "clinician", "channel": "email", "status": "sent",
                               "sentAt": "2026-11-23T15:00:00+00:00", "error": None}]
    (channel, to, subject, text), = sender.sent
    assert (channel, to, subject) == ("email", "lee@clinic.example", "MoveMint: Ada felt unwell")
    assert text.startswith("Ada reported feeling unwell at 10:00 a.m. on Monday, November 23 (America/Toronto), "
                           "during Sit to stand.")
    assert "Their note: “dizzy when I stood up”" in text
    assert "Emergency contact: Daniel (Son), 416-555-0142." in text
    assert "acknowledge" in text


def test_the_emergency_contact_is_texted_only_if_the_patient_agreed(patient_client, ada, sender, clock):
    unwell(patient_client)
    assert [s[0] for s in sender.sent] == ["email"]  # not agreed: the clinician only
    assert consent(patient_client).json()["textWhenUnwell"] is True
    body = unwell(patient_client, note="chest feels tight").json()
    assert [a["to"] for a in body["alerts"]] == ["clinician", "emergency_contact"]
    channel, to, _, text = sender.sent[-1]
    assert (channel, to) == ("sms", "+14165550142")
    assert text == "MoveMint: Ada reported feeling unwell during their exercises at 10:00 a.m. Please check on Ada."
    assert "chest" not in text  # no health details beyond the report itself


def test_saving_the_contact_without_the_setting_keeps_it_and_removing_the_contact_resets_it(patient_client, ada):
    consent(patient_client)
    kept = patient_client.put("/api/me/emergency-contact", json={"name": "Daniel", "phone": "416-555-0199"})
    assert kept.json()["textWhenUnwell"] is True
    patient_client.delete("/api/me/emergency-contact")
    assert patient_client.put("/api/me/emergency-contact",
                              json={"name": "Sam", "phone": "416-555-0100"}).json()["textWhenUnwell"] is False


def test_what_cant_be_sent_is_recorded_as_skipped(patient_client, ada, clinician, db, sender, clock):
    clinician.alert_email = None
    db.commit()
    patient_client.put("/api/me/emergency-contact", json={"name": "Daniel", "phone": "555 0142 99",
                                                          "textWhenUnwell": True})
    body = unwell(patient_client).json()
    assert body["alertSent"] is False
    assert [(a["to"], a["status"], a["error"]) for a in body["alerts"]] == [
        ("clinician", "skipped", "The clinician has no alert email."),
        ("emergency_contact", "skipped", "The emergency contact's number can't be texted.")]
    assert sender.sent == []


def test_no_clinician_and_no_consent_means_no_alerts(patient_client, sender, clock):
    body = unwell(patient_client).json()
    assert body["alertSent"] is False and body["alerts"] == []


# ----------------------------------------------------------------------------------------- sending modes

def test_off_by_default_alerts_wait_and_nobody_is_told(patient_client, ada, db, clock):
    body = unwell(patient_client).json()  # the test app uses the default settings: NOTIFY_MODE=off
    assert body["alertSent"] is False and body["alerts"][0]["status"] == "pending"
    assert db.scalar(select(models.Alert)).attempts == 0


def test_log_mode_writes_the_message_to_the_log(app, patient_client, ada, clock, monkeypatch):
    logged = []
    monkeypatch.setattr(notify.LOGGER, "info", lambda message, *args: logged.append(message % args))
    app.state.sender = notify.LogSender()
    body = unwell(patient_client).json()
    assert body["alerts"][0]["status"] == "logged" and body["alertSent"] is False
    assert "lee@clinic.example" in logged[0] and "Ada reported feeling unwell" in logged[0]


def test_a_failed_send_never_loses_the_report_and_is_retried(app, patient_client, ada, db, clock):
    app.state.sender = FakeSender(fail=True)
    response = unwell(patient_client)
    assert response.status_code == 201
    alert = response.json()["alerts"][0]
    assert (alert["status"], alert["error"]) == ("failed", "Throttling: rate exceeded")
    assert db.scalar(select(models.UnwellReport)) is not None
    working = FakeSender()
    assert retry_alerts(db, working, NOW + timedelta(minutes=5)) == 1
    db.expire_all()
    assert db.scalar(select(models.Alert)).status == "sent" and len(working.sent) == 1
    assert retry_alerts(db, working, NOW + timedelta(minutes=10)) == 0  # sent ones aren't sent again


def test_retries_stop_after_five_tries_or_a_day(app, patient_client, ada, db, clock):
    app.state.sender = FakeSender(fail=True)
    unwell(patient_client)
    alert = db.scalar(select(models.Alert))
    alert.created_at = NOW
    db.commit()
    failing = FakeSender(fail=True)
    for minute in range(1, 6):
        retry_alerts(db, failing, NOW + timedelta(minutes=minute))
    db.expire_all()
    assert db.scalar(select(models.Alert)).attempts == notify.MAX_ATTEMPTS
    assert retry_alerts(db, FakeSender(), NOW + timedelta(minutes=10)) == 0
    alert = db.scalar(select(models.Alert))
    alert.attempts = 1
    db.commit()
    assert retry_alerts(db, FakeSender(), NOW + timedelta(hours=25)) == 0  # too late to be useful


def test_aws_sends_email_with_ses_and_texts_with_sns():
    calls = []

    class Client:
        def __getattr__(self, name):
            return lambda **kwargs: calls.append((name, kwargs))

    sender = AwsSender("alerts@movemint.example", ses=Client(), sns=Client())
    email = models.Alert(channel="email", destination="lee@clinic.example", subject="S", body="B")
    text = models.Alert(channel="sms", destination="+14165550142", body="T")
    assert sender.send(email) == "sent" and sender.send(text) == "sent"
    (ses, sent), (sns, published) = calls
    assert ses == "send_email" and sent["Source"] == "alerts@movemint.example"
    assert sent["Destination"] == {"ToAddresses": ["lee@clinic.example"]}
    assert sent["Message"]["Body"]["Text"]["Data"] == "B"
    assert sns == "publish" and published["PhoneNumber"] == "+14165550142"
    assert published["MessageAttributes"]["AWS.SNS.SMS.SMSType"]["StringValue"] == "Transactional"

    class Broken:
        def send_email(self, **kwargs):
            raise TimeoutError("read timed out")

    with pytest.raises(SendError, match="TimeoutError"):
        AwsSender("alerts@movemint.example", ses=Broken()).send(email)
    with pytest.raises(ValueError, match="NOTIFY_FROM_EMAIL"):
        AwsSender(None)


def test_settings():
    assert Settings.from_env({}).notify_mode == "off"
    settings = Settings.from_env({"NOTIFY_MODE": "AWS", "NOTIFY_FROM_EMAIL": "alerts@movemint.example"})
    assert (settings.notify_mode, settings.notify_from_email) == ("aws", "alerts@movemint.example")
    with pytest.raises(ValueError, match="NOTIFY_MODE"):
        Settings.from_env({"NOTIFY_MODE": "email"})


@pytest.mark.parametrize("phone, expected", [
    ("416-555-0142", "+14165550142"), ("(416) 555 0142", "+14165550142"), ("1 416 555 0142", "+14165550142"),
    ("+44 20 7946 0958", "+442079460958"), ("555 0142 99", None), ("", None), (None, None),
])
def test_textable_numbers(phone, expected):
    assert textable(phone) == expected


# ------------------------------------------------------------------------------------ clinician and admin

def test_the_clinician_sees_what_was_sent_for_each_report(clinician_client, patient_client, ada, sender, clock):
    report = unwell(patient_client).json()
    detail = clinician_client.get(f"/api/patients/{ada.id}").json()
    assert detail["unwellReports"][0]["alerts"] == [{"to": "clinician", "channel": "email", "status": "sent",
                                                     "sentAt": "2026-11-23T15:00:00+00:00", "error": None}]
    acknowledged = clinician_client.post(f"/api/patients/{ada.id}/unwell-reports/{report['id']}/acknowledge").json()
    assert acknowledged["report"]["alerts"][0]["status"] == "sent"


def test_clinician_alert_email_is_set_when_added(db):
    lee = add_clinician(db, "Lee", "sub-lee2", "lee@clinic.example")
    assert lee.alert_email == "lee@clinic.example"
    assert add_clinician(db, "Lee", "sub-lee2", "lee.new@clinic.example").alert_email == "lee.new@clinic.example"
    assert add_clinician(db, "Lee", "sub-lee2").alert_email == "lee.new@clinic.example"  # left out: unchanged
    with pytest.raises(SystemExit, match="isn't an email"):
        add_clinician(db, "Kim", "sub-kim", "not an email")


def test_send_alerts_command(db, patient_client, ada, clock):
    unwell(patient_client)  # pending: the test app's NOTIFY_MODE is off
    alert = db.scalar(select(models.Alert))
    alert.created_at = datetime.now(timezone.utc)
    db.commit()
    result = handler({"command": "send-alerts"}, environ={"DATABASE_URL": TEST_DATABASE_URL, "NOTIFY_MODE": "log"})
    assert result == {"ok": True, "command": "send-alerts", "tried": 1, "mode": "log"}
    db.expire_all()
    assert db.scalar(select(models.Alert)).status == "logged"
