"""Invite a patient by email: a referral code, sent to them with a link that opens the Join screen.

  POST /api/invites                 clinician: {first_name, email, days_valid?} makes a code for that
                                    person and emails it; returns the code like GET /api/referral-codes
  POST /api/invites/{code}/resend   clinician: email the same code again (at most MAX_SENDS in all)
  POST /api/invites/lookup          no sign-in: {code} -> {status, first_name, clinician}, so the Join
                                    screen can greet them ("Lee invited you") and say at once if the
                                    invite was used or ran out. Names only for an active invite.
  Cancel an invite with POST /api/referral-codes/{code}/expire, like any code.

The link is APP_URL/join#invite=<code>. The code is after "#", so it never reaches the server, CloudFront
logs or the API in the address; opening the link only fills in the Join form and never redeems the code
(mail scanners such as Outlook's Safe Links open links before the patient does). The lookup is a POST
for the same reason. The email names the clinician and the patient, and nothing about their health.

Only someone whose verified sign-in email is the address the invite went to can redeem it (accounts.py),
so a forwarded or leaked link is no use to anyone else. The address is kept only while the invite can be
used: it's cleared when the code is redeemed, cancelled or runs out (accounts.forget_expired_invites, also
run by the migrate handler's {"command": "forget-invites"}). The printed handout still works: an invite is
a referral code with an address attached, delivered another way.

Sent with NOTIFY_MODE like alerts (notify.py): off records "not_sent", log writes the email to the log.
"""

from dataclasses import dataclass
from html import escape
from http import HTTPStatus
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator

from .core import clock
from .core.clock import aware
from .accounts import (DEFAULT_DAYS_VALID, EMAIL, code_status, code_view, forget_expired_invites, make_code, mask_email, normalize_code)
from .audit import record
from .deps import ApiError, get_db, require_clinician
from .models import DEFAULT_TIMEZONE, ReferralCode, User
from .notify import SendError, get_sender

router = APIRouter(prefix="/api")
MAX_SENDS = 5
DEV_APP_URL = "http://localhost:5174"


class InviteIn(BaseModel):
    model_config = {"extra": "forbid"}
    first_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    days_valid: int = Field(DEFAULT_DAYS_VALID, ge=1, le=90)

    @field_validator("first_name")
    @classmethod
    def _tidy(cls, value):
        value = " ".join(value.split())
        if not value:
            raise ValueError("first_name is empty")
        return value


class LookupIn(BaseModel):
    model_config = {"extra": "forbid"}
    code: str = Field(min_length=1, max_length=32)


@dataclass
class InviteMessage:
    """What a sender needs (the same attributes as an Alert), plus an HTML version."""

    destination: str
    subject: str
    body: str
    html: str
    channel: str = "email"
    recipient: str = "patient"


def app_url(settings):
    """Where the link points, or None when real emails would carry a localhost link."""
    if settings.app_url:
        return settings.app_url
    return None if settings.notify_mode == "aws" else DEV_APP_URL


def _day(moment, zone):
    local = aware(moment).astimezone(ZoneInfo(zone))
    return f"{local:%A, %B} {local.day}"


def invite_message(code, clinician, base_url):
    """(subject, text, html). Who invited them and how to start; no health details, no exercises."""
    link = f"{base_url}/join#invite={code.code}"
    spaced = f"{code.code[:4]} {code.code[4:]}"
    until = _day(code.expires_at, clinician.timezone or DEFAULT_TIMEZONE)
    who = clinician.first_name
    subject = f"{who}, your clinician, invited you to MoveMint"
    text = "\n\n".join([
        f"Hello {code.invite_first_name},",
        f"{who}, your clinician, invited you to MoveMint, an app for doing your exercises at home.",
        f"To start, open this link: {link}",
        f"This invitation works until {until}. If it runs out, ask your care team to send a new one.",
        f"If the link doesn't open: go to {base_url}, choose “I have a code” and type {spaced}.",
        "If you weren't expecting this, you can ignore it.",
    ])
    name, who_html, link_html = escape(code.invite_first_name), escape(who), escape(link, quote=True)
    p = 'style="margin:0 0 20px;font-size:20px;line-height:1.5;color:#14201c"'
    html = f"""<!doctype html>
<html lang="en"><body style="margin:0;padding:24px;background:#f6f4ee;font-family:Verdana,Arial,sans-serif">
<div style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:12px;padding:32px">
<p {p}>Hello {name},</p>
<p {p}>{who_html}, your clinician, invited you to MoveMint, an app for doing your exercises at home.</p>
<p style="margin:32px 0"><a href="{link_html}" style="display:inline-block;padding:20px 48px;border-radius:10px;background:#055443;color:#ffffff;font-size:26px;font-weight:bold;text-decoration:none">Start</a></p>
<p {p}>This invitation works until {escape(until)}. If it runs out, ask your care team to send a new one.</p>
<p {p}>If the button doesn’t work: go to {escape(base_url)}, choose “I have a code” and type
<strong style="letter-spacing:2px">{spaced}</strong>.</p>
<p style="margin:0;font-size:16px;color:#4a5752">If you weren’t expecting this, you can ignore it.</p>
</div></body></html>"""
    return subject, text, html


def send_invite(code, clinician, sender, base_url):
    """Email the invite once and record how it went on the code (not committed). Never raises."""
    subject, text, html = invite_message(code, clinician, base_url)
    code.invite_sends += 1
    try:
        outcome = sender.send(InviteMessage(code.invite_email, subject, text, html))
    except SendError:
        code.invite_delivery = "failed"
        return
    code.invite_delivery = outcome or "not_sent"  # None: NOTIFY_MODE=off
    if outcome:
        code.invite_sent_at = clock.utcnow()


def _base_url(request):
    url = app_url(request.app.state.settings)
    if url is None:
        raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE, "Email invitations aren't set up yet. Give the patient a "
                       "printed code instead.", "invites_not_configured")
    return url


@router.post("/invites", status_code=HTTPStatus.CREATED)
def create_invite(body: InviteIn, request: Request, clinician=Depends(require_clinician), db=Depends(get_db),
                  sender=Depends(get_sender)):
    email = body.email.strip().lower()
    if not EMAIL.fullmatch(email):
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "That doesn't look like an email address. Check it and "
                       "try again.", "invalid_email")
    from .clinician_invites import has_open_clinician_invite  # here to avoid an import cycle

    if has_open_clinician_invite(db, email):
        raise ApiError(HTTPStatus.CONFLICT, "This address has an open invitation to join a clinic as a clinician. "
                       "Use the patient's own email.", "clinician_invite_open")
    base_url = _base_url(request)
    code = make_code(db, clinician, body.days_valid)
    code.invite_first_name, code.invite_email = body.first_name, email
    send_invite(code, clinician, sender, base_url)
    # The address is masked here too: the log is kept for years, after the address itself is forgotten.
    record(db, clinician, "invite.sent", code=code.code, to=mask_email(email), delivery=code.invite_delivery)
    db.commit()
    db.refresh(code)
    return code_view(code)


@router.post("/invites/{code}/resend")
def resend_invite(code: str, request: Request, clinician=Depends(require_clinician), db=Depends(get_db),
                  sender=Depends(get_sender)):
    row = db.get(ReferralCode, normalize_code(code))
    if row is None or row.clinician_id != clinician.id or row.invite_first_name is None:
        raise ApiError(HTTPStatus.NOT_FOUND, "No such invitation.", "not_found")
    status = code_status(row)
    if status == "redeemed":
        raise ApiError(HTTPStatus.CONFLICT, "They have already joined.", "code_used")
    if status == "expired" or row.invite_email is None:
        raise ApiError(HTTPStatus.CONFLICT, "This invitation has run out. Send a new one.", "code_expired")
    if row.invite_sends >= MAX_SENDS:
        raise ApiError(HTTPStatus.TOO_MANY_REQUESTS, f"This invitation has been sent {MAX_SENDS} times. Check the "
                       "address, or cancel it and send a new one.", "too_many_sends")
    send_invite(row, clinician, sender, _base_url(request))
    record(db, clinician, "invite.resent", code=row.code, to=mask_email(row.invite_email),
           delivery=row.invite_delivery)
    db.commit()
    return code_view(row)


@router.post("/invites/lookup")
def lookup_invite(body: LookupIn, db=Depends(get_db)):
    """No sign-in: the person opening the link has no account yet. Says only whether the code can be used
    and, for an active invite, the names in the email itself (which the link's holder already has)."""
    row = db.get(ReferralCode, normalize_code(body.code))
    if row is None:
        raise ApiError(HTTPStatus.NOT_FOUND, "That code didn't work. Check it with your care team.", "invalid_code")
    status = {"active": "active", "redeemed": "used", "expired": "expired"}[code_status(row)]
    if status != "active" or row.invite_first_name is None:
        return {"status": status, "first_name": None, "clinician": None}
    clinician = db.get(User, row.clinician_id)
    return {"status": status, "first_name": row.invite_first_name, "clinician": clinician.first_name}


def forget_invites_now(db):
    """The scheduled clean-up (migrate handler): forget the addresses of invites, patient and clinician,
    that ran out unused."""
    from .clinician_invites import forget_expired_clinician_invites  # here to avoid an import cycle

    count = forget_expired_invites(db) + forget_expired_clinician_invites(db)
    if count:
        record(db, None, "invites.forgotten", count=count)
    db.commit()
    return count
