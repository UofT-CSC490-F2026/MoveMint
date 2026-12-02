"""Clinician invitations (clinician_invites.py): a head invites by email; the person signs up themselves and
accepts with that verified email. The clinic: Hana (head) and Lee (clinician, from conftest)."""

from datetime import datetime, timedelta, timezone
import logging
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.clinician_invites import INVITE_DAYS
from backend.app.invites import MAX_SENDS, forget_invites_now
from backend.app.notify import LogSender

from .conftest import make_clinician
from .test_invites import FakeSender, id_token

NEW_SUB = "sub-sam"
SAM_EMAIL = "sam@clinic.example"


@pytest.fixture
def sender(app):
    app.state.sender = FakeSender()
    return app.state.sender


@pytest.fixture
def hana(db, clinician):
    return make_clinician(db, "Hana", "sub-hana", role="head")


@pytest.fixture
def head_client(app, hana, bearer):
    return TestClient(app, headers=bearer(hana.cognito_sub))


@pytest.fixture
def sam_client(app, bearer, make_token):
    """Someone signed in with Cognito as sam@clinic.example, with no MoveMint account yet."""
    return TestClient(app, headers={**bearer(NEW_SUB), **id_token(make_token, NEW_SUB, SAM_EMAIL)})


def invite(client, name="Sam", email="Sam@Clinic.example", **extra):
    return client.post("/api/clinic/invites", json={"firstName": name, "email": email, **extra})


def row(db, invite_id):
    found = db.get(models.ClinicianInvite, uuid.UUID(invite_id))
    db.refresh(found)
    return found


# ------------------------------------------------------------------------------------------------- inviting

def test_a_head_invites_by_email_with_a_link_that_carries_nothing(head_client, sender, db):
    answer = invite(head_client)
    assert answer.status_code == 201, answer.text
    body = answer.json()
    assert body["firstName"] == "Sam" and body["role"] == "clinician" and body["status"] == "open"
    assert body["email"] == "s•••@clinic.example" and body["invitedBy"]["firstName"] == "Hana"
    (message,) = sender.sent
    assert message.destination == SAM_EMAIL
    assert message.subject == "Hana invited you to join Test clinic on MoveMint"
    assert "http://localhost:5174/clinician-invite " in message.body and "#" not in message.body
    assert "sign in with this email address" in message.body
    saved = row(db, body["id"])
    assert saved.email == SAM_EMAIL and saved.delivery == "sent" and saved.sends == 1
    assert saved.expires_at - saved.created_at == timedelta(days=INVITE_DAYS)
    event = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "clinician.invited"))
    assert event.detail["inviteId"] == body["id"] and SAM_EMAIL not in str(event.detail)


def test_with_notify_mode_log_the_email_goes_to_the_log(app, head_client, caplog):
    app.state.sender = LogSender()
    with caplog.at_level(logging.INFO, logger="movemint.notify"):
        answer = invite(head_client)
    assert answer.json()["delivery"] == "logged"
    assert "Hana invited you to join Test clinic" in caplog.text


def test_names_in_the_email_are_escaped(head_client, sender):
    invite(head_client, name="<b>Sam</b>")
    assert "<b>Sam</b>" not in sender.sent[0].html and "&lt;b&gt;Sam&lt;/b&gt;" in sender.sent[0].html


@pytest.mark.parametrize("call", [
    lambda c: invite(c),
    lambda c: c.get("/api/clinic/invites"),
    lambda c: c.post(f"/api/clinic/invites/{uuid.uuid4()}/resend"),
    lambda c: c.delete(f"/api/clinic/invites/{uuid.uuid4()}"),
])
def test_only_heads_manage_invitations(clinician_client, sender, call):
    answer = call(clinician_client)
    assert answer.status_code == 403 and answer.json()["code"] == "not_head"


def test_patients_cannot_invite(patient_client, sender):
    assert invite(patient_client).status_code == 403


@pytest.mark.parametrize("email,code", [("not-an-email", "invalid_email")])
def test_the_address_must_look_like_one(head_client, sender, email, code):
    answer = invite(head_client, email=email)
    assert answer.status_code == 422 and answer.json()["code"] == code


def test_one_open_invitation_per_address_across_clinics(head_client, sender, db):
    assert invite(head_client).status_code == 201
    again = invite(head_client, email="SAM@clinic.example")
    assert again.status_code == 409 and again.json()["code"] == "invite_open"


def test_an_address_with_an_open_patient_invitation_is_refused_and_the_other_way_round(
        head_client, clinician_client, sender):
    patient_invite = clinician_client.post("/api/invites", json={"first_name": "Grace", "email": "grace@example.com"})
    assert patient_invite.status_code == 201
    answer = invite(head_client, email="grace@example.com")
    assert answer.status_code == 409 and answer.json()["code"] == "patient_invite_open"
    assert invite(head_client).status_code == 201
    answer = clinician_client.post("/api/invites", json={"first_name": "Sam", "email": SAM_EMAIL})
    assert answer.status_code == 409 and answer.json()["code"] == "clinician_invite_open"


def test_an_address_a_clinician_already_uses_is_refused(head_client, clinician, sender, db):
    clinician.alert_email = "lee@clinic.example"
    db.commit()
    answer = invite(head_client, email="lee@clinic.example")
    assert answer.status_code == 409 and answer.json()["code"] == "already_member"


def test_the_list_shows_open_and_run_out_invitations_but_not_cancelled_ones(head_client, sender, db):
    first = invite(head_client).json()
    second = invite(head_client, name="Priya", email="priya@clinic.example").json()
    head_client.delete(f"/api/clinic/invites/{second['id']}")
    listed = head_client.get("/api/clinic/invites").json()
    assert [(i["firstName"], i["status"]) for i in listed] == [("Sam", "open")]
    row(db, first["id"]).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert head_client.get("/api/clinic/invites").json()[0]["status"] == "expired"


def test_another_clinics_head_cant_touch_the_invitation(app, head_client, sender, bearer, db):
    other = models.Clinic(name="Other clinic")
    db.add(other)
    db.flush()
    make_clinician(db, "Bo", "sub-bo", role="head", clinic=other)
    invite_id = invite(head_client).json()["id"]
    bo = TestClient(app, headers=bearer("sub-bo"))
    assert bo.get("/api/clinic/invites").json() == []
    assert bo.post(f"/api/clinic/invites/{invite_id}/resend").status_code == 404
    assert bo.delete(f"/api/clinic/invites/{invite_id}").status_code == 404


def test_resend_up_to_a_limit(head_client, sender, db):
    invite_id = invite(head_client).json()["id"]
    for _ in range(MAX_SENDS - 1):
        assert head_client.post(f"/api/clinic/invites/{invite_id}/resend").status_code == 200
    answer = head_client.post(f"/api/clinic/invites/{invite_id}/resend")
    assert answer.status_code == 429 and answer.json()["code"] == "too_many_sends"
    assert len(sender.sent) == MAX_SENDS


def test_a_run_out_invitation_cant_be_resent(head_client, sender, db):
    invite_id = invite(head_client).json()["id"]
    row(db, invite_id).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    answer = head_client.post(f"/api/clinic/invites/{invite_id}/resend")
    assert answer.status_code == 409 and answer.json()["code"] == "invite_expired"


def test_cancel_forgets_the_address(head_client, sam_client, sender, db):
    invite_id = invite(head_client).json()["id"]
    cancelled = head_client.delete(f"/api/clinic/invites/{invite_id}")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert row(db, invite_id).email is None
    assert head_client.post(f"/api/clinic/invites/{invite_id}/resend").json()["code"] == "invite_cancelled"
    assert sam_client.get("/api/me/clinician-invite").json() is None
    assert sam_client.post("/api/me/clinician-invite/accept").json()["code"] == "no_invite"
    assert invite(head_client).status_code == 201  # the address can be invited again


# ------------------------------------------------------------------------------------------------ accepting

def test_signing_up_with_the_invited_email_finds_the_invitation_and_accepts_it(head_client, sam_client, sender, db):
    invite_id = invite(head_client).json()["id"]
    assert sam_client.get("/api/me").json()["code"] == "not_registered"
    found = sam_client.get("/api/me/clinician-invite").json()
    assert found == {"id": invite_id, "clinicName": "Test clinic", "invitedByFirstName": "Hana", "role": "clinician",
                     "firstName": "Sam", "status": "open", "expiresAt": found["expiresAt"]}

    accepted = sam_client.post("/api/me/clinician-invite/accept")
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["role"] == "clinician" and accepted.json()["first_name"] == "Sam"
    assert sam_client.get("/api/patients").json()["patients"] == []

    sam = db.scalar(select(models.User).where(models.User.cognito_sub == NEW_SUB))
    assert sam.alert_email == SAM_EMAIL
    member = db.scalar(select(models.ClinicMember).where(models.ClinicMember.user_id == sam.id))
    assert member.role == "clinician" and member.removed_at is None
    saved = row(db, invite_id)
    assert saved.accepted_user_id == sam.id and saved.email is None
    event = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "clinician.joined"))
    assert event.actor_id == sam.id and SAM_EMAIL not in str(event.detail)
    assert head_client.get("/api/clinic/invites").json() == []


def test_a_head_invitation_makes_a_head(head_client, sam_client, sender):
    invite(head_client, role="head")
    sam_client.post("/api/me/clinician-invite/accept")
    assert sam_client.get("/api/clinic/invites").status_code == 200


def test_accepting_twice_fails(head_client, sam_client, sender):
    invite(head_client)
    assert sam_client.post("/api/me/clinician-invite/accept").status_code == 201
    again = sam_client.post("/api/me/clinician-invite/accept")
    assert again.status_code == 404 and again.json()["code"] == "no_invite"


def test_another_email_cant_accept(app, head_client, sender, bearer, make_token):
    invite(head_client)
    other = TestClient(app, headers={**bearer(NEW_SUB), **id_token(make_token, NEW_SUB, "someone@else.example")})
    assert other.get("/api/me/clinician-invite").json() is None
    assert other.post("/api/me/clinician-invite/accept").json()["code"] == "no_invite"


@pytest.mark.parametrize("headers", ["none", "unverified"])
def test_without_a_verified_email_nothing_is_found(app, head_client, sender, bearer, make_token, headers):
    invite(head_client)
    extra = {} if headers == "none" else id_token(make_token, NEW_SUB, SAM_EMAIL, verified=False)
    client = TestClient(app, headers={**bearer(NEW_SUB), **extra})
    assert client.get("/api/me/clinician-invite").json() is None
    assert client.post("/api/me/clinician-invite/accept").status_code == 404


def test_a_run_out_invitation_cant_be_accepted(head_client, sam_client, sender, db):
    invite_id = invite(head_client).json()["id"]
    row(db, invite_id).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert sam_client.get("/api/me/clinician-invite").json()["status"] == "expired"
    answer = sam_client.post("/api/me/clinician-invite/accept")
    assert answer.status_code == 409 and answer.json()["code"] == "invite_expired"


def test_a_patients_sign_in_is_asked_for_a_work_email(app, head_client, sender, patient, bearer, make_token, db):
    """Ada already has a patient account; an invitation to her address can't turn it into a clinician."""
    invite(head_client, name="Ada", email="ada@example.com")
    ada = TestClient(app, headers={**bearer(patient.cognito_sub), **id_token(make_token, patient.cognito_sub,
                                                                             "ada@example.com")})
    assert ada.get("/api/me/clinician-invite").json() is None
    answer = ada.post("/api/me/clinician-invite/accept")
    assert answer.status_code == 409 and answer.json()["code"] == "use_work_email"
    db.refresh(patient)
    assert patient.role == "patient"


def test_the_clean_up_forgets_run_out_addresses(head_client, sender, db):
    invite_id = invite(head_client).json()["id"]
    row(db, invite_id).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert forget_invites_now(db) == 1
    saved = row(db, invite_id)
    assert saved.email is None and saved.first_name == "Sam"
