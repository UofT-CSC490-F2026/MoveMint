"""Invite a clinician to a clinic by email; they accept by signing in with that address
(docs/backend-handover.md, Clinics and care teams).

Heads of the clinic:
  POST   /api/clinic/invites              {firstName, email, role?}  role: clinician (default) or head
  GET    /api/clinic/invites              the clinic's invitations not yet accepted or cancelled
  POST   /api/clinic/invites/{id}/resend  email it again (at most MAX_SENDS in all)
  DELETE /api/clinic/invites/{id}         cancel it
Someone signed in who has no MoveMint account yet (backend: not_registered):
  GET  /api/me/clinician-invite           the invitation for their verified email, or null
  POST /api/me/clinician-invite/accept    become a clinician in that clinic

The emailed link (APP_URL/clinician-invite) opens a page where they sign in or create their account with
that address, and carries nothing: the invite is found by the verified
email in the ID token (X-Id-Token), so a forwarded email is no use to anyone else. People sign up
themselves, as patients do; there is no Cognito console step.

An address can have one open invitation at a time, across all clinics, and not while it has an open
patient invitation. A sign-in that already has a MoveMint account (a patient, or a clinician) can't accept:
the clinician is asked to use their work email. The check is made on accepting, because the database
doesn't keep patients' email addresses.

The address is kept only while the invitation can be used: cleared when it's accepted, cancelled or runs
out (forget_expired_clinician_invites, run with the patient invites' clean-up). first_name stays, so the
head's list still says who it was for. The audit log records ids, never the address.
"""

from datetime import timedelta
from html import escape
from http import HTTPStatus
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, Request
from pydantic import ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .core import clock
from .core.clock import as_utc, aware
from .core.schemas import CamelModel
from .access import require_head
from .accounts import EMAIL, mask_email, me_view
from .audit import record
from .deps import ApiError, get_claims, get_db, get_verified_email
from .invites import MAX_SENDS, InviteMessage, _base_url, _day
from .models import DEFAULT_TIMEZONE, Clinic, ClinicMember, ClinicianInvite, ReferralCode, User
from .notify import SendError, get_sender

router = APIRouter(prefix="/api")
INVITE_DAYS = 7


class ClinicianInviteIn(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")
    first_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    role: Literal["clinician", "head"] = "clinician"

    @field_validator("first_name")
    @classmethod
    def _tidy(cls, value):
        value = " ".join(value.split())
        if not value:
            raise ValueError("firstName is empty")
        return value


def invite_status(row):
    if row.accepted_at is not None:
        return "accepted"
    if row.cancelled_at is not None:
        return "cancelled"
    if aware(row.expires_at) <= clock.utcnow() or row.email is None:
        return "expired"
    return "open"


def invite_view(row, inviter=None):
    return {"id": str(row.id), "firstName": row.first_name, "role": row.role, "status": invite_status(row),
            "email": mask_email(row.email) if row.email else None,
            "invitedBy": {"id": str(inviter.id), "firstName": inviter.first_name} if inviter else None,
            "createdAt": as_utc(row.created_at), "expiresAt": as_utc(row.expires_at),
            "sentAt": as_utc(row.sent_at), "sends": row.sends, "delivery": row.delivery}


# ------------------------------------------------------------------------------------------------- the email

def invite_message(row, clinic, inviter, base_url):
    """(subject, text, html). Who invited them, to which clinic, and how to accept."""
    link = f"{base_url}/clinician-invite"
    until = _day(row.expires_at, (inviter.timezone if inviter else None) or DEFAULT_TIMEZONE)
    as_what = "as a head of the clinic" if row.role == "head" else "as a clinician"
    if inviter is not None:
        subject = f"{inviter.first_name} invited you to join {clinic.name} on MoveMint"
        opening = f"{inviter.first_name} invited you to join {clinic.name} on MoveMint {as_what}."
    else:
        subject = f"{clinic.name} is ready on MoveMint"
        opening = f"MoveMint set up {clinic.name} for you. You'll join {as_what}."
    steps = (f"To accept, open {link} and sign in with this email address. If you don't have a MoveMint "
             "account yet, create one with this same address.")
    lines = [f"Hello {row.first_name},", opening, steps,
             f"This invitation works until {until}.", "If you weren't expecting this, you can ignore it."]
    text = "\n\n".join(lines)
    p = 'style="margin:0 0 20px;font-size:18px;line-height:1.5;color:#14201c"'
    html = f"""<!doctype html>
<html lang="en"><body style="margin:0;padding:24px;background:#f6f4ee;font-family:Verdana,Arial,sans-serif">
<div style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px">
<p {p}>Hello {escape(row.first_name)},</p>
<p {p}>{escape(opening)}</p>
<p style="margin:32px 0"><a href="{escape(link, quote=True)}" style="display:inline-block;padding:16px 40px;border-radius:10px;background:#055443;color:#ffffff;font-size:22px;font-weight:bold;text-decoration:none">Sign in to accept</a></p>
<p {p}>Sign in with this email address. If you don’t have a MoveMint account yet, create one with this same address.</p>
<p {p}>This invitation works until {escape(until)}.</p>
<p style="margin:0;font-size:16px;color:#4a5752">If you weren’t expecting this, you can ignore it.</p>
</div></body></html>"""
    return subject, text, html


def send_clinician_invite(row, clinic, inviter, sender, base_url):
    """Email the invitation once and record how it went on the row (not committed). Never raises."""
    subject, text, html = invite_message(row, clinic, inviter, base_url)
    row.sends += 1
    try:
        outcome = sender.send(InviteMessage(row.email, subject, text, html, recipient="clinician"))
    except SendError:
        row.delivery = "failed"
        return
    row.delivery = outcome or "not_sent"  # None: NOTIFY_MODE=off
    if outcome:
        row.sent_at = clock.utcnow()


# --------------------------------------------------------------------------------------- making invitations

def forget_expired_clinician_invites(db, at=None):
    """Clear the address of clinician invitations that ran out unaccepted (not committed). Returns how many."""
    result = db.execute(update(ClinicianInvite)
                        .where(ClinicianInvite.email.is_not(None), ClinicianInvite.expires_at <= (at or clock.utcnow()))
                        .values(email=None))
    return result.rowcount or 0


def has_open_clinician_invite(db, email):
    return db.scalar(select(ClinicianInvite.id).where(ClinicianInvite.email == email,
                                                      ClinicianInvite.expires_at > clock.utcnow())) is not None


def create_clinician_invite(db, clinic, first_name, email, role, inviter, sender, base_url):
    """Make and send an invitation (not committed). inviter None: MoveMint (admin.py). Raises ApiError when
    the address can't be invited."""
    email = email.strip().lower()
    if not EMAIL.fullmatch(email):
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "That doesn't look like an email address. Check it and "
                       "try again.", "invalid_email")
    forget_expired_clinician_invites(db)
    if has_open_clinician_invite(db, email):
        raise ApiError(HTTPStatus.CONFLICT, "This address already has an open invitation.", "invite_open")
    if db.scalar(select(ReferralCode.code).where(ReferralCode.invite_email == email, ReferralCode.redeemed_at.is_(None),
                                                 ReferralCode.expires_at > clock.utcnow())) is not None:
        raise ApiError(HTTPStatus.CONFLICT, "This address was invited as a patient. Use the clinician's work email.",
                       "patient_invite_open")
    in_a_clinic = db.scalar(select(User.id).join(ClinicMember, ClinicMember.user_id == User.id)
                            .where(User.alert_email == email, ClinicMember.removed_at.is_(None)))
    if in_a_clinic is not None:
        raise ApiError(HTTPStatus.CONFLICT, "A clinician already uses this address.", "already_member")
    created = clock.utcnow()
    row = ClinicianInvite(clinic_id=clinic.id, first_name=first_name, email=email, role=role,
                          invited_by=inviter.id if inviter else None, created_at=created,
                          expires_at=created + timedelta(days=INVITE_DAYS))
    db.add(row)
    db.flush()
    send_clinician_invite(row, clinic, inviter, sender, base_url)
    record(db, inviter, "clinician.invited", inviteId=str(row.id), clinicId=str(clinic.id), role=role,
           delivery=row.delivery)
    return row


def _clinic_invite(db, membership, invite_id):
    row = db.get(ClinicianInvite, invite_id)
    if row is None or row.clinic_id != membership.clinic_id:
        raise ApiError(HTTPStatus.NOT_FOUND, "No such invitation.", "not_found")
    return row


def _closed(row):
    status = invite_status(row)
    if status == "accepted":
        raise ApiError(HTTPStatus.CONFLICT, "They have already joined.", "invite_accepted")
    if status == "cancelled":
        raise ApiError(HTTPStatus.CONFLICT, "This invitation was cancelled. Send a new one.", "invite_cancelled")
    return status


@router.post("/clinic/invites", status_code=HTTPStatus.CREATED)
def invite_clinician(body: ClinicianInviteIn, request: Request, head=Depends(require_head), db=Depends(get_db),
                     sender=Depends(get_sender)):
    user, membership = head
    base_url = _base_url(request)
    row = create_clinician_invite(db, db.get(Clinic, membership.clinic_id), body.first_name, body.email, body.role,
                                  user, sender, base_url)
    try:
        db.commit()
    except IntegrityError:  # the same address invited at the same moment
        db.rollback()
        raise ApiError(HTTPStatus.CONFLICT, "This address already has an open invitation.", "invite_open") from None
    return invite_view(row, user)


@router.get("/clinic/invites")
def list_clinician_invites(head=Depends(require_head), db=Depends(get_db)):
    _, membership = head
    rows = list(db.scalars(select(ClinicianInvite)
                           .where(ClinicianInvite.clinic_id == membership.clinic_id,
                                  ClinicianInvite.accepted_at.is_(None), ClinicianInvite.cancelled_at.is_(None))
                           .order_by(ClinicianInvite.created_at.desc())))
    ids = {row.invited_by for row in rows if row.invited_by}
    inviters = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return [invite_view(row, inviters.get(row.invited_by)) for row in rows]


@router.post("/clinic/invites/{invite_id}/resend")
def resend_clinician_invite(invite_id: uuid.UUID, request: Request, head=Depends(require_head), db=Depends(get_db),
                            sender=Depends(get_sender)):
    user, membership = head
    row = _clinic_invite(db, membership, invite_id)
    if _closed(row) == "expired":
        raise ApiError(HTTPStatus.CONFLICT, "This invitation has run out. Send a new one.", "invite_expired")
    if row.sends >= MAX_SENDS:
        raise ApiError(HTTPStatus.TOO_MANY_REQUESTS, f"This invitation has been sent {MAX_SENDS} times. Check the "
                       "address, or cancel it and send a new one.", "too_many_sends")
    inviter = db.get(User, row.invited_by) if row.invited_by else None
    send_clinician_invite(row, db.get(Clinic, membership.clinic_id), inviter, sender, _base_url(request))
    record(db, user, "clinician.invite_resent", inviteId=str(row.id), delivery=row.delivery)
    db.commit()
    return invite_view(row, inviter)


@router.delete("/clinic/invites/{invite_id}")
def cancel_clinician_invite(invite_id: uuid.UUID, head=Depends(require_head), db=Depends(get_db)):
    user, membership = head
    row = _clinic_invite(db, membership, invite_id)
    _closed(row)
    row.cancelled_at, row.email = clock.utcnow(), None
    record(db, user, "clinician.invite_cancelled", inviteId=str(row.id))
    db.commit()
    return invite_view(row)


# ------------------------------------------------------------------------------------------------ accepting

def _registered(db, claims):
    return db.scalar(select(User).where(User.cognito_sub == claims["sub"]))


def _invite_for(db, email, lock=False):
    """The invitation still holding this address (not accepted, cancelled or forgotten), or None."""
    if not email:
        return None
    query = select(ClinicianInvite).where(ClinicianInvite.email == email)
    return db.scalar(query.with_for_update() if lock else query)


@router.get("/me/clinician-invite")
def my_clinician_invite(claims=Depends(get_claims), email=Depends(get_verified_email), db=Depends(get_db)):
    """For the sign-in screen after not_registered: is there an invitation for this verified email?
    null when there isn't, or when this sign-in already has an account."""
    if _registered(db, claims) is not None:
        return None
    row = _invite_for(db, email)
    if row is None:
        return None
    clinic = db.get(Clinic, row.clinic_id)
    inviter = db.get(User, row.invited_by) if row.invited_by else None
    return {"id": str(row.id), "clinicName": clinic.name, "invitedByFirstName": inviter.first_name if inviter else None,
            "role": row.role, "firstName": row.first_name, "status": invite_status(row),
            "expiresAt": as_utc(row.expires_at)}


@router.post("/me/clinician-invite/accept", status_code=HTTPStatus.CREATED)
def accept_clinician_invite(claims=Depends(get_claims), email=Depends(get_verified_email), db=Depends(get_db)):
    row = _invite_for(db, email, lock=True)  # row lock: two tabs accepting at once can't both succeed
    if row is None:
        raise ApiError(HTTPStatus.NOT_FOUND, "There's no invitation for this email address.", "no_invite")
    if invite_status(row) == "expired":
        raise ApiError(HTTPStatus.CONFLICT, "This invitation has run out. Ask the clinic for a new one.",
                       "invite_expired")
    if _registered(db, claims) is not None:
        raise ApiError(HTTPStatus.CONFLICT, "This email address already has a MoveMint account. Use your work email "
                       "to join the clinic.", "use_work_email")
    user = User(role="clinician", first_name=row.first_name, cognito_sub=claims["sub"], alert_email=email)
    db.add(user)
    try:
        db.flush()
        db.add(ClinicMember(clinic_id=row.clinic_id, user_id=user.id, role=row.role, joined_at=clock.utcnow()))
        row.accepted_at, row.accepted_user_id, row.email = clock.utcnow(), user.id, None
        record(db, user, "clinician.joined", inviteId=str(row.id), clinicId=str(row.clinic_id), role=row.role)
        db.commit()
    except IntegrityError:  # the same sign-in accepted at the same moment
        db.rollback()
        raise ApiError(HTTPStatus.CONFLICT, "This account was just set up. Please try again.", "conflict") from None
    return me_view(user)
