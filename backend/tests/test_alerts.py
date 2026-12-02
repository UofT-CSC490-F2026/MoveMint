""""I feel unwell" alerts: an email to the clinician, an email (or a text, when texts are on) to the
emergency contact if the patient agreed, recorded in an outbox, sent straight away, retried if sending failed."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from backend.app import models, notify
from backend.app.core import clock as app_clock
from backend.app.config import Settings
from backend.app.migrate import handler
from backend.app.notify import AwsSender, SendError, retry_alerts, textable, without_plus

from .conftest import TEST_DATABASE_URL, assign

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)  # 10:00 a.m. in Toronto, Monday


class FakeSender:
    mode = "fake"
    sms_enabled = False

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, alert):
        if self.fail:
            raise SendError("Throttling: rate exceeded")
        self.sent.append((alert.channel, alert.destination, alert.subject, alert.body))
        return "sent"


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)


@pytest.fixture
def sender(app):
    app.state.sender = FakeSender()
    return app.state.sender


@pytest.fixture
def ada(db, patient, clinician):
    """Lee's patient, with an emergency contact who has an email; Lee has an alert email."""
    clinician.alert_email = "lee@clinic.example"
    db.add(models.Patient(user_id=patient.id, clinician_id=clinician.id, emergency_contact_name="Daniel",
                          emergency_contact_phone="416-555-0142", emergency_contact_relationship="Son",
                          emergency_contact_email="daniel@example.com"))
    db.flush()
    assign(db, patient.id, clinician.id)
    db.commit()
    return patient


def unwell(client, **body):
    return client.post("/api/alerts/unwell", json={"exerciseId": "sit_to_stand", **body})


def consent(client, yes=True, email="daniel@example.com"):
    return client.put("/api/me/emergency-contact", json={"name": "Daniel", "phone": "416-555-0142", "relationship": "Son",
                                                         "email": email, "notifyWhenUnwell": yes})


def without_contact_email(db, patient, agreed=True):
    """A contact saved before contacts had an email, whose patient had agreed to texts."""
    row = db.get(models.Patient, patient.id)
    row.emergency_contact_email, row.notify_contact_when_unwell = None, agreed
    db.commit()


def test_possible_fall_is_distinct_and_retries_do_not_duplicate(patient_client, ada, sender, clock, db, clinician_client):
    body = {"eventId": "b2ab07a7-37b3-4afc-847e-2460212cf07a", "exerciseId": "sit_to_stand",
            "resolution": "unanswered", "notifyContact": True}
    first = patient_client.post("/api/alerts/fall", json=body)
    assert first.status_code == 201
    assert [a["to"] for a in first.json()["alerts"]] == ["clinician", "emergency_contact"]
    assert "possible fall" in sender.sent[0][2]
    assert "did not answer" in sender.sent[0][3]
    assert sender.sent[1][:3] == ("email", "daniel@example.com", "MoveMint: possible fall for Ada")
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


def test_fall_message_requires_session_opt_in_even_with_unwell_consent(patient_client, ada, sender):
    consent(patient_client)
    response = patient_client.post("/api/alerts/fall", json={
        "eventId": "e694d9f3-2ab2-4116-86e5-53417d7b542b", "resolution": "requested_help"})
    assert response.status_code == 201
    assert [a["to"] for a in response.json()["alerts"]] == ["clinician"]
    assert "asked for help" in sender.sent[0][3]


def test_a_fall_opt_in_with_no_way_to_reach_the_contact_is_saved_and_skipped(patient_client, ada, db, sender):
    without_contact_email(db, ada, agreed=False)
    response = patient_client.post("/api/alerts/fall", json={
        "eventId": "0f8b0c8e-55d4-4c47-9d5b-5f1e7f4d6a11", "resolution": "requested_help", "notifyContact": True})
    assert response.status_code == 201  # a safety report is never refused
    assert [(a["to"], a["status"], a["error"]) for a in response.json()["alerts"]][1] == (
        "emergency_contact", "skipped", "The emergency contact has no email address.")
    assert [s[0] for s in sender.sent] == ["email"]  # the clinician only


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
    assert "Emergency contact: Daniel (Son), 416-555-0142, daniel@example.com." in text
    assert "acknowledge" in text


def test_the_emergency_contact_is_emailed_only_if_the_patient_agreed(patient_client, ada, sender, clock):
    unwell(patient_client)
    assert [s[0] for s in sender.sent] == ["email"]  # not agreed: the clinician only
    assert consent(patient_client).json()["notifyWhenUnwell"] is True
    body = unwell(patient_client, note="chest feels tight").json()
    assert [(a["to"], a["channel"]) for a in body["alerts"]] == [("clinician", "email"), ("emergency_contact", "email")]
    channel, to, subject, text = sender.sent[-1]
    assert (channel, to, subject) == ("email", "daniel@example.com", "MoveMint: Ada reported feeling unwell")
    assert text.startswith("MoveMint: Ada reported feeling unwell during their exercises at 10:00 a.m. "
                           "Please check on Ada.\n\n")
    assert "named you as their emergency contact" in text
    assert "chest" not in text  # no health details beyond the report itself


def test_with_texts_on_a_contact_without_email_is_texted(patient_client, ada, db, sender, clock):
    sender.sms_enabled = True
    without_contact_email(db, ada)
    body = unwell(patient_client).json()
    assert body["alerts"][1]["channel"] == "sms"
    channel, to, subject, text = sender.sent[-1]
    assert (channel, to, subject) == ("sms", "+14165550142", None)
    assert text == "MoveMint: Ada reported feeling unwell during their exercises at 10:00 a.m. Please check on Ada."


def test_saving_the_contact_without_the_setting_keeps_it_and_removing_the_contact_resets_it(patient_client, ada, db):
    consent(patient_client)
    kept = patient_client.put("/api/me/emergency-contact", json={"name": "Daniel", "phone": "416-555-0142",
                                                                 "email": "daniel@example.com"})
    assert kept.json()["notifyWhenUnwell"] is True
    patient_client.delete("/api/me/emergency-contact")
    db.expire_all()
    assert db.get(models.Patient, ada.id).emergency_contact_email is None
    assert patient_client.put("/api/me/emergency-contact",
                              json={"name": "Sam", "phone": "416-555-0100"}).json()["notifyWhenUnwell"] is False


def test_agreeing_needs_an_email_while_texts_are_off(patient_client, ada, sender):
    refused = consent(patient_client, email=None)
    assert refused.status_code == 422 and refused.json()["code"] == "contact_email_needed"
    assert patient_client.get("/api/me/emergency-contact").json()["notifyWhenUnwell"] is False  # nothing saved
    sender.sms_enabled = True  # a number that can be texted is enough when texts are on
    assert consent(patient_client, email=None).json()["notifyWhenUnwell"] is True


def test_a_contact_email_must_look_like_one_and_is_masked_in_the_audit_log(patient_client, ada, db):
    bad = consent(patient_client, email="daniel at example")
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_email"
    assert consent(patient_client, email="  daniel@example.com ").json()["email"] == "daniel@example.com"
    event = db.scalars(select(models.AuditEvent).where(models.AuditEvent.action == "contact.changed")).one()
    assert event.detail == {"notifyWhenUnwell": True, "email": "d•••@example.com"}


def test_what_cant_be_sent_is_recorded_as_skipped(patient_client, ada, clinician, db, sender, clock):
    clinician.alert_email = None
    db.commit()
    without_contact_email(db, ada)
    body = unwell(patient_client).json()
    assert body["alertSent"] is False
    assert [(a["to"], a["status"], a["error"]) for a in body["alerts"]] == [
        ("clinician", "skipped", "The clinician has no alert email."),
        ("emergency_contact", "skipped", "The emergency contact has no email address.")]
    sender.sms_enabled = True
    row = db.get(models.Patient, ada.id)
    row.emergency_contact_phone = "555 0142 99"
    db.commit()
    assert unwell(patient_client).json()["alerts"][1]["error"] == "The emergency contact's number can't be texted."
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


def test_a_slow_send_leaves_the_rest_for_send_alerts_so_the_report_answers_quickly(app, patient_client, ada, db, clock,
                                                                                  monkeypatch):
    now = [0.0]
    monkeypatch.setattr(notify, "_clock", lambda: now[0])

    class SlowSender(FakeSender):
        def send(self, alert):
            now[0] += notify.SEND_BUDGET + 1  # this one send used up the whole budget
            return super().send(alert)

    app.state.sender = SlowSender()
    consent(patient_client)
    body = unwell(patient_client).json()
    assert [(a["to"], a["status"]) for a in body["alerts"]] == [("clinician", "sent"), ("emergency_contact", "pending")]
    assert [s[1] for s in app.state.sender.sent] == ["lee@clinic.example"]  # the clinician goes first
    working = FakeSender()
    assert retry_alerts(db, working, NOW + timedelta(minutes=5)) == 1
    assert [s[1] for s in working.sent] == ["daniel@example.com"]


def test_the_api_tries_once_quickly_and_scheduled_jobs_retry_patiently():
    settings = Settings.from_env({"NOTIFY_MODE": "aws", "NOTIFY_FROM_EMAIL": "alerts@movemint.example"})
    quick, patient = notify.make_sender(settings, quick=True), notify.make_sender(settings)
    assert quick.client_settings == {"connect_timeout": 2, "read_timeout": 3,
                                     "retries": {"mode": "standard", "total_max_attempts": 1}}
    assert patient.client_settings["retries"]["total_max_attempts"] == 3
    worst = quick.client_settings["connect_timeout"] + quick.client_settings["read_timeout"]
    assert notify.SEND_BUDGET + worst < 15  # the app gives up on a fall report after 15 s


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

    sender = AwsSender("alerts@movemint.example", ses=Client(), sns=Client(), sms_enabled=True)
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


def test_strip_plus_sends_to_the_base_inbox():
    assert without_plus("lee+demo+2@clinic.example") == "lee@clinic.example"
    assert without_plus("lee@clinic.example") == "lee@clinic.example"
    calls = []

    class Client:
        def send_email(self, **kwargs):
            calls.append(kwargs["Destination"]["ToAddresses"])

    email = models.Alert(channel="email", destination="lee+demo@clinic.example", subject="S", body="B")
    AwsSender("a@movemint.example", ses=Client()).send(email)
    AwsSender("a@movemint.example", ses=Client(), strip_plus=True).send(email)
    assert calls == [["lee+demo@clinic.example"], ["lee@clinic.example"]]
    assert not Settings.from_env({}).email_strip_plus
    assert Settings.from_env({"EMAIL_STRIP_PLUS": "true"}).email_strip_plus
    settings = Settings.from_env({"NOTIFY_MODE": "aws", "NOTIFY_FROM_EMAIL": "a@movemint.example",
                                  "EMAIL_STRIP_PLUS": "true"})
    assert notify.make_sender(settings, quick=True).strip_plus


def test_with_texts_off_senders_refuse_them():
    text = models.Alert(channel="sms", destination="+14165550142", body="T")
    for sender in (AwsSender("alerts@movemint.example", sns=object()), notify.LogSender()):
        with pytest.raises(SendError, match="NOTIFY_SMS=off"):
            sender.send(text)


def test_settings():
    assert Settings.from_env({}).notify_mode == "off"
    settings = Settings.from_env({"NOTIFY_MODE": "AWS", "NOTIFY_FROM_EMAIL": "alerts@movemint.example"})
    assert (settings.notify_mode, settings.notify_from_email) == ("aws", "alerts@movemint.example")
    with pytest.raises(ValueError, match="NOTIFY_MODE"):
        Settings.from_env({"NOTIFY_MODE": "email"})
    assert Settings.from_env({}).notify_sms is False
    assert Settings.from_env({"NOTIFY_SMS": " On "}).notify_sms is True
    with pytest.raises(ValueError, match="NOTIFY_SMS"):
        Settings.from_env({"NOTIFY_SMS": "yes"})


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


def test_send_alerts_command(db, patient_client, ada, clock):
    unwell(patient_client)  # pending: the test app's NOTIFY_MODE is off
    alert = db.scalar(select(models.Alert))
    alert.created_at = datetime.now(timezone.utc)
    db.commit()
    result = handler({"command": "send-alerts"}, environ={"DATABASE_URL": TEST_DATABASE_URL, "NOTIFY_MODE": "log"})
    assert result == {"ok": True, "command": "send-alerts", "tried": 1, "mode": "log"}
    db.expire_all()
    assert db.scalar(select(models.Alert)).status == "logged"
