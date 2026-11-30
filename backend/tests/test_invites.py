"""Email invites: a referral code sent to one address, redeemable only by that verified email."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.invites import MAX_SENDS
from backend.app.main import create_app
from backend.app.migrate import handler
from backend.app.notify import AwsSender, SendError
from backend.app.sessions import SessionProcessor

from .conftest import TEST_DATABASE_URL, assign, make_clinician, clinic_of


class FakeSender:
    mode = "aws"
    sms_enabled = False

    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, message):
        if self.fail:
            raise SendError("SES is down")
        self.sent.append(message)
        return "sent"


@pytest.fixture
def sender(app):
    app.state.sender = FakeSender()
    return app.state.sender


def invite(client, name="Grace", email="Grace@Example.com", **extra):
    return client.post("/api/invites", json={"first_name": name, "email": email, **extra})


def id_token(make_token, sub, email, verified=True):
    return {"X-Id-Token": make_token(sub, token_use="id", email=email, email_verified=verified)}


def join(client, bearer, code, sub="sub-grace", headers=None):
    return client.post("/api/patients", json={"referral_code": code, "first_name": "Grace", "birth_year": 1948},
                       headers={**bearer(sub), **(headers or {})})


# --------------------------------------------------------------------------------------------- sending

def test_the_invite_is_emailed_with_a_link_that_keeps_the_code_out_of_the_address(clinician_client, sender, db):
    response = invite(clinician_client, name="  Grace  Ho ")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "active"
    assert body["invite"]["first_name"] == "Grace Ho" and body["invite"]["email"] == "grace@example.com"
    assert body["invite"]["delivery"] == "sent" and body["invite"]["sends"] == 1
    (message,) = sender.sent
    assert message.destination == "grace@example.com" and message.channel == "email"
    assert message.subject == "Lee, your clinician, invited you to MoveMint"
    link = f"http://localhost:5173/join#invite={body['code']}"
    assert link in message.body and f'href="{link}"' in message.html and ">Start</a>" in message.html
    assert message.body.startswith("Hello Grace Ho,")
    event = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "invite.sent"))
    assert event.detail == {"code": body["code"], "to": "g•••@example.com", "delivery": "sent"}


def test_off_mode_records_the_invite_as_not_sent(clinician_client):
    body = invite(clinician_client).json()  # the test app's default NOTIFY_MODE is off
    assert body["invite"]["delivery"] == "not_sent" and body["invite"]["sent_at"] is None


def test_a_failed_send_still_makes_the_code(clinician_client, app):
    app.state.sender = FakeSender(fail=True)
    body = invite(clinician_client).json()
    assert body["invite"]["delivery"] == "failed"
    listed = clinician_client.get("/api/referral-codes").json()
    assert listed[0]["code"] == body["code"] and listed[0]["status"] == "active"


def test_names_in_the_email_are_escaped(clinician_client, sender):
    invite(clinician_client, name="<b>Grace</b>")
    assert "<b>Grace</b>" not in sender.sent[0].html and "&lt;b&gt;Grace&lt;/b&gt;" in sender.sent[0].html


def test_a_bad_address_is_refused_and_nothing_is_made(clinician_client, db):
    for email in ["grace", "grace@example", "gr ace@example.com"]:
        answer = invite(clinician_client, email=email)
        assert answer.status_code == 422 and answer.json()["code"] == "invalid_email", email
    assert invite(clinician_client, name=" ").status_code == 422
    assert db.scalars(select(models.ReferralCode)).all() == []


def test_patients_cannot_invite(patient_client):
    assert invite(patient_client).status_code == 403


def test_real_email_needs_the_app_address(settings, data_dirs, engine, clinician, bearer, db):
    app = create_app(replace(settings, notify_mode="aws", notify_from_email="hi@movemint.example"),
                     SessionProcessor(data_dirs), engine)
    app.state.sender = FakeSender()
    client = TestClient(app, headers=bearer(clinician.cognito_sub))
    answer = invite(client)
    assert answer.status_code == 503 and answer.json()["code"] == "invites_not_configured"
    assert db.scalars(select(models.ReferralCode)).all() == []
    app.state.settings = replace(app.state.settings, app_url="https://movemint.example")
    assert invite(client).status_code == 201
    assert "https://movemint.example/join#invite=" in app.state.sender.sent[0].body


def test_ses_gets_the_html_version_too():
    calls = []

    class Client:
        def send_email(self, **kwargs):
            calls.append(kwargs)

    from backend.app.invites import InviteMessage
    AwsSender("hi@movemint.example", ses=Client()).send(InviteMessage("g@example.com", "Hi", "text", "<p>html</p>"))
    assert calls[0]["Message"]["Body"] == {"Text": {"Data": "text", "Charset": "UTF-8"},
                                           "Html": {"Data": "<p>html</p>", "Charset": "UTF-8"}}


# ---------------------------------------------------------------------------------------- resend, cancel

def test_resend_sends_the_same_code_up_to_a_limit(clinician_client, sender, db):
    code = invite(clinician_client).json()["code"]
    for sends in range(2, MAX_SENDS + 1):
        answer = clinician_client.post(f"/api/invites/{code}/resend")
        assert answer.status_code == 200 and answer.json()["invite"]["sends"] == sends
    assert len(sender.sent) == MAX_SENDS and {m.destination for m in sender.sent} == {"grace@example.com"}
    answer = clinician_client.post(f"/api/invites/{code}/resend")
    assert answer.status_code == 429 and answer.json()["code"] == "too_many_sends"
    assert db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "invite.resent")) is not None


def test_cancel_forgets_the_address_and_stops_resends(clinician_client, sender, db):
    code = invite(clinician_client).json()["code"]
    cancelled = clinician_client.post(f"/api/referral-codes/{code}/expire").json()
    assert cancelled["status"] == "expired" and cancelled["invite"]["email"] is None
    assert cancelled["invite"]["first_name"] == "Grace"  # still says who it was for
    assert clinician_client.post(f"/api/invites/{code}/resend").json()["code"] == "code_expired"


def test_plain_codes_and_other_clinicians_invites_cannot_be_resent(clinician_client, app, bearer, db):
    plain = clinician_client.post("/api/referral-codes").json()["code"]
    assert clinician_client.post(f"/api/invites/{plain}/resend").status_code == 404
    make_clinician(db, "Kim", "sub-kim")
    db.commit()
    code = invite(clinician_client).json()["code"]
    kim = TestClient(app, headers=bearer("sub-kim"))
    assert kim.post(f"/api/invites/{code}/resend").status_code == 404


def test_expired_invites_forget_their_address(clinician_client, db):
    code = invite(clinician_client).json()["code"]
    row = db.get(models.ReferralCode, code)
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert handler({"command": "forget-invites"}, environ={"DATABASE_URL": TEST_DATABASE_URL}) == {
        "ok": True, "command": "forget-invites", "forgotten": 1}
    db.refresh(row)
    assert row.invite_email is None and row.invite_first_name == "Grace"
    listed = clinician_client.get("/api/referral-codes").json()
    assert listed[0]["status"] == "expired" and listed[0]["invite"]["email"] is None


def test_listing_codes_also_forgets_expired_addresses(clinician_client, db):
    code = invite(clinician_client).json()["code"]
    row = db.get(models.ReferralCode, code)
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert clinician_client.get("/api/referral-codes").json()[0]["invite"]["email"] is None


# ------------------------------------------------------------------------------------------------ lookup

def test_lookup_needs_no_sign_in_and_says_only_what_the_join_screen_needs(client, clinician_client, db):
    code = invite(clinician_client).json()["code"]
    assert client.post("/api/invites/lookup", json={"code": code.lower()}).json() == {
        "status": "active", "first_name": "Grace", "clinician": "Lee"}
    row = db.get(models.ReferralCode, code)
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert client.post("/api/invites/lookup", json={"code": code}).json() == {
        "status": "expired", "first_name": None, "clinician": None}
    answer = client.post("/api/invites/lookup", json={"code": "ZZZZ9999"})
    assert answer.status_code == 404 and answer.json()["code"] == "invalid_code"


def test_lookup_never_redeems(client, clinician_client, bearer, make_token):
    code = invite(clinician_client).json()["code"]
    for _ in range(3):
        client.post("/api/invites/lookup", json={"code": code})
    assert join(client, bearer, code, headers=id_token(make_token, "sub-grace", "grace@example.com")).status_code == 201


# ---------------------------------------------------------------------------------------------- redeeming

def test_the_invited_email_can_join_and_the_address_is_then_forgotten(client, clinician_client, bearer, make_token,
                                                                      db, clinician):
    code = invite(clinician_client).json()["code"]
    answer = join(client, bearer, code, headers=id_token(make_token, "sub-grace", "GRACE@example.com"))
    assert answer.status_code == 201, answer.text
    row = db.get(models.ReferralCode, code)
    db.refresh(row)
    assert row.invite_email is None and row.redeemed_at is not None
    listed = clinician_client.get("/api/referral-codes").json()[0]
    assert listed["status"] == "redeemed" and listed["patient"]["first_name"] == "Grace"


@pytest.mark.parametrize("email, verified", [("someone@else.com", True), ("grace@example.com", False)])
def test_a_forwarded_link_is_no_use_to_anyone_else(client, clinician_client, bearer, make_token, email, verified):
    code = invite(clinician_client).json()["code"]
    answer = join(client, bearer, code, headers=id_token(make_token, "sub-grace", email, verified))
    assert answer.status_code == 403 and answer.json()["code"] == "invite_wrong_email"
    assert answer.json()["error"] == ("This invitation was sent to g•••@example.com. Use that email, or ask your "
                                      "care team for a new one.")


def test_the_id_token_must_be_the_same_persons(client, clinician_client, bearer, make_token):
    code = invite(clinician_client).json()["code"]
    assert join(client, bearer, code).json()["code"] == "invite_wrong_email"  # no ID token at all
    stolen = id_token(make_token, "sub-someone-else", "grace@example.com")
    assert join(client, bearer, code, headers=stolen).json()["code"] == "invite_wrong_email"
    access_as_id = {"X-Id-Token": make_token("sub-grace")}
    assert join(client, bearer, code, headers=access_as_id).json()["code"] == "invite_wrong_email"


def test_plain_codes_need_no_id_token(client, clinician_client, bearer):
    code = clinician_client.post("/api/referral-codes").json()["code"]
    assert join(client, bearer, code).status_code == 201


def test_an_existing_patient_joins_a_new_clinician(app, db, clinician, bearer, make_token):
    kim = make_clinician(db, "Kim", "sub-kim")
    grace = models.User(role="patient", first_name="Grace", cognito_sub="sub-grace",
                        participant_id=models.new_participant_id())
    db.add_all([kim, grace])
    db.flush()
    db.add(models.Patient(user_id=grace.id, clinician_id=kim.id, status="discharged"))
    db.flush()
    assign(db, grace.id, kim.id)
    db.add(models.ReferralCode(code="OLDC2345", clinician_id=kim.id, clinic_id=clinic_of(db, kim), patient_id=grace.id,
                               expires_at=datetime.now(timezone.utc), redeemed_at=datetime.now(timezone.utc)))
    db.commit()
    lee_client = TestClient(app, headers=bearer(clinician.cognito_sub))
    code = invite(lee_client).json()["code"]
    grace_client = TestClient(app, headers={**bearer("sub-grace"),
                                            **id_token(make_token, "sub-grace", "grace@example.com")})

    answer = grace_client.post("/api/me/referral-code", json={"referral_code": code})
    assert answer.status_code == 400 and answer.json()["code"] == "birth_year_needed"
    answer = grace_client.post("/api/me/referral-code", json={"referral_code": code, "birth_year": 1948})
    assert answer.status_code == 200, answer.text

    patient = db.get(models.Patient, grace.id)
    db.refresh(patient)
    assert patient.clinician_id == clinician.id and patient.status == "active" and patient.birth_year == 1948
    assert [p["id"] for p in lee_client.get("/api/patients").json()["patients"]] == [str(grace.id)]
    event = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "code.redeemed"))
    assert event.patient_id == grace.id and event.detail["fromClinicianId"] == str(kim.id)
    again = grace_client.post("/api/me/referral-code", json={"referral_code": code})
    assert again.json()["code"] == "code_used"


def test_redeeming_as_an_existing_patient_checks_the_email_too(patient_client, clinician_client, db, patient):
    db.add(models.Patient(user_id=patient.id, birth_year=1950))
    db.commit()
    code = invite(clinician_client).json()["code"]
    answer = patient_client.post("/api/me/referral-code", json={"referral_code": code})
    assert answer.status_code == 403 and answer.json()["code"] == "invite_wrong_email"


def test_clinicians_cannot_redeem_codes_for_themselves(clinician_client):
    code = clinician_client.post("/api/referral-codes").json()["code"]
    assert clinician_client.post("/api/me/referral-code", json={"referral_code": code}).status_code == 403
