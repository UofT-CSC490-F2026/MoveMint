"""Who am I, patient sign-up with a referral code, clinicians' referral codes and alert email.

Sign-up flow: the patient creates a Cognito account in the app (email + password, handled by
Cognito), then sends POST /api/patients with the code from their care team, their first name and their
year of birth (only the year: clinicians see their age to within a year).
That redeems the code and creates their users row with a new random participant_id. Clinician
accounts are created by an admin (python -m backend.app.admin add-clinician).

Free accounts sign up without a code: POST /api/patients/self with their name, year of birth, the
self-check answers and whether their recordings may improve MoveMint. They get a starter plan
(self_guided.py) and no care team until they add a clinician with a code (POST /api/me/referral-code).

A code can also be emailed to the patient as an invite (invites.py). Then only someone whose verified
sign-in email is the one it was sent to can redeem it: the app sends its Cognito ID token in X-Id-Token,
since the access token has no email.

  POST /api/me/referral-code   patient with an account already (discharged, or moving to another
                               clinician): {referral_code, birth_year?} joins the code's clinician.
                               birth_year is needed only if they never gave it.

  PUT /api/me/training-consent   patient: {trainingConsent} whether their recordings may improve MoveMint

  GET /api/me/alert-email   clinician: {email} where "I feel unwell" alerts go (null: none, not emailed)
  PUT /api/me/alert-email   clinician: {email} change it; audit-logged with the old and new address
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from http import HTTPStatus
import re
import secrets

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from . import patient_api
from .audit import record
from .birth_year import check_birth_year
from .access import membership, replace_care_team
from .deps import ApiError, get_claims, get_current_user, get_db, get_verified_email, require_clinician, require_patient
from .ratelimit import limit_signups
from .models import DEFAULT_TIMEZONE, ClinicMember, Patient, ReferralCode, User, known_timezone, new_participant_id
from .self_guided import SelfCheckIn, make_starter_plan

router = APIRouter(prefix="/api")

# No 0/O, 1/I/L: easier to read out and type for older adults.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
DEFAULT_DAYS_VALID = 14
# Same check as admin add-clinician and reminders: something@something.something, no spaces.
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def now():
    return datetime.now(timezone.utc)


def aware(value):
    """SQLite returns naive datetimes; Postgres returns aware ones. Treat naive as UTC."""
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


def normalize_code(raw):
    """'abcd-efgh', 'ABCD EFGH' and 'abcdefgh' are the same code."""
    return re.sub(r"[\s-]", "", raw).upper()


def new_code():
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def display_view(user):
    return {"textSize": user.display_text_size, "contrast": user.display_contrast,
            "captions": user.display_captions, "skeleton": user.display_skeleton, "outline": user.display_outline}


def me_view(user):
    # participant_id stays server-side: the server sets it on uploads, the browser never needs it.
    # display: their text size, colours and camera layout, so the app can apply them as soon as they sign in.
    return {"id": str(user.id), "role": user.role, "first_name": user.first_name, "display": display_view(user)}


def account_view(db, user):
    """me_view, and for patients their tier ("free" or "care_team") and training consent, so every screen
    can word things for whether anyone else is told."""
    view = me_view(user)
    patient = db.get(Patient, user.id) if user.role == "patient" else None
    if patient is not None:
        view |= {"tier": patient.tier, "trainingConsent": patient.training_consent}
    return view


class NameIn(BaseModel):
    model_config = {"extra": "forbid"}
    firstName: str = Field(min_length=1, max_length=100)

    @field_validator("firstName")
    @classmethod
    def _tidy(cls, value):
        value = " ".join(value.split())
        if not value:
            raise ValueError("firstName is empty")
        return value


class DisplayIn(BaseModel):
    """null = not chosen (standard size; colours follow the device; words on screen shown). Fields left out
    are unchanged."""

    model_config = {"extra": "forbid"}
    textSize: Literal["standard", "large", "largest"] | None = None
    contrast: Literal["standard", "high"] | None = None
    captions: bool | None = None
    skeleton: bool | None = None  # the camera view's lines over the joints; null = not chosen: shown
    outline: bool | None = None  # the camera view's body outline, where to stand; null = not chosen: shown
    # Older apps still send the camera layout they had (side, big or mirror). Accepted and ignored for one
    # release: there is one camera view now.
    cameraLayout: Literal["side", "big", "mirror"] | None = None


def code_status(code):
    if code.redeemed_at is not None:
        return "redeemed"
    return "expired" if aware(code.expires_at) <= now() else "active"


def invite_view(code):
    """None for a plain code. email is null once the invite can't be used any more (it's forgotten)."""
    if code.invite_first_name is None:
        return None
    return {"first_name": code.invite_first_name, "email": code.invite_email, "delivery": code.invite_delivery,
            "sent_at": aware(code.invite_sent_at), "sends": code.invite_sends}


def code_view(code, patient=None):
    return {"code": code.code, "status": code_status(code), "created_at": aware(code.created_at),
            "expires_at": aware(code.expires_at), "redeemed_at": aware(code.redeemed_at),
            "patient": me_view(patient) if patient else None, "invite": invite_view(code)}


def mask_email(email):
    """g•••@example.com: enough for the patient to recognise their address, not enough to read it out."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}•••@{domain}"


def forget_expired_invites(db, at=None):
    """Clear the email of invites that ran out unused (not committed). Returns how many."""
    result = db.execute(update(ReferralCode)
                        .where(ReferralCode.invite_email.is_not(None), ReferralCode.redeemed_at.is_(None),
                               ReferralCode.expires_at <= (at or now()))
                        .values(invite_email=None))
    return result.rowcount or 0


def redeemable_code(db, raw, email):
    """The code row (locked), if it can be redeemed now by someone whose verified email is email
    (None: not known). Raises ApiError with a plain reason otherwise."""
    # Row lock on Postgres, so two sign-ups can't redeem the same code at once.
    code = db.scalar(select(ReferralCode).where(ReferralCode.code == normalize_code(raw)).with_for_update())
    if code is None:
        raise ApiError(HTTPStatus.BAD_REQUEST, "That code didn't work. Check it with your care team.", "invalid_code")
    if code.redeemed_at is not None:
        raise ApiError(HTTPStatus.BAD_REQUEST, "This code has already been used. Ask your care team for a new one.",
                       "code_used")
    creator = db.scalar(select(ClinicMember.id).where(ClinicMember.user_id == code.clinician_id,
                                                      ClinicMember.clinic_id == code.clinic_id,
                                                      ClinicMember.removed_at.is_(None)))
    # A code also stops working when whoever made it has left that clinic (clinic_api.py expires them too).
    if aware(code.expires_at) <= now() or creator is None:
        raise ApiError(HTTPStatus.BAD_REQUEST, "This code has expired. Ask your care team for a new one.",
                       "code_expired")
    if code.invite_email and code.invite_email != email:
        raise ApiError(HTTPStatus.FORBIDDEN, f"This invitation was sent to {mask_email(code.invite_email)}. "
                       "Use that email, or ask your care team for a new one.", "invite_wrong_email")
    return code


def make_code(db, clinician, days_valid):
    """A new unused code row for this clinician, in their clinic (added, not committed)."""
    for _ in range(5):
        value = new_code()
        if db.get(ReferralCode, value) is None:
            break
    else:
        raise ApiError(HTTPStatus.INTERNAL_SERVER_ERROR, "Couldn't make a unique code. Try again.", "code_collision")
    code = ReferralCode(code=value, clinician_id=clinician.id, clinic_id=membership(db, clinician).clinic_id,
                        expires_at=now() + timedelta(days=days_valid), invite_sends=0)
    db.add(code)
    return code


class NewPatientIn(BaseModel):
    """What every patient sign-up gives: their name, year of birth and time zone."""

    first_name: str = Field(min_length=1, max_length=100)
    birth_year: int = Field(ge=1900, le=2100)
    # The browser's zone (Intl.DateTimeFormat().resolvedOptions().timeZone), so "today" is their day.
    timezone: str | None = Field(None, max_length=64)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value):
        if value is not None and not known_timezone(value):
            raise ValueError("timezone must be an IANA name such as America/Toronto")
        return value

    @field_validator("first_name")
    @classmethod
    def _strip(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("first_name is empty")
        return value


class SignupIn(NewPatientIn):
    referral_code: str = Field(min_length=1, max_length=32)


class FreeSignupIn(NewPatientIn):
    model_config = {"extra": "forbid"}
    self_check: SelfCheckIn
    training_consent: bool = False


class ConsentIn(BaseModel):
    model_config = {"extra": "forbid"}
    trainingConsent: bool


class AlertEmailIn(BaseModel):
    model_config = {"extra": "forbid"}
    email: str = Field(max_length=254)


class CodeIn(BaseModel):
    days_valid: int = Field(DEFAULT_DAYS_VALID, ge=1, le=90)


class RedeemIn(BaseModel):
    model_config = {"extra": "forbid"}
    referral_code: str = Field(min_length=1, max_length=32)
    birth_year: int | None = Field(None, ge=1900, le=2100)
    # Free accounts joining a clinician: false = "Start fresh", the care team sees their history from now on only.
    share_history: bool = True


@router.get("/me")
def me(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    # smsEnabled: whether texts can be chosen anywhere (NOTIFY_SMS), so the app can hide them when they can't.
    return {**account_view(db, user), "smsEnabled": request.app.state.sender.sms_enabled}


@router.put("/me/name")
def set_name(body: NameIn, user=Depends(get_current_user), db=Depends(get_db)):
    """The name MoveMint calls them (patients and clinicians). Patients' care team sees it too."""
    if body.firstName != user.first_name:
        record(db, user, "name.changed", user.id if user.role == "patient" else None,
               previous=user.first_name, firstName=body.firstName)
        user.first_name = body.firstName
        db.commit()
    return me_view(user)


@router.get("/me/display")
def get_display(user=Depends(get_current_user)):
    return display_view(user)


@router.put("/me/display")
def set_display(body: DisplayIn, user=Depends(get_current_user), db=Depends(get_db)):
    """Patients and clinicians alike. Only the fields sent change."""
    sent = body.model_fields_set
    if "textSize" in sent:
        user.display_text_size = body.textSize
    if "contrast" in sent:
        user.display_contrast = body.contrast
    if "captions" in sent:
        user.display_captions = body.captions
    if "skeleton" in sent:
        user.display_skeleton = body.skeleton
    if "outline" in sent:
        user.display_outline = body.outline
    record(db, user, "display.changed", user.id if user.role == "patient" else None,
           textSize=user.display_text_size, contrast=user.display_contrast,
           captions=user.display_captions, skeleton=user.display_skeleton, outline=user.display_outline)
    db.commit()
    return display_view(user)


@router.put("/me/training-consent")
def set_training_consent(body: ConsentIn, user=Depends(require_patient), db=Depends(get_db)):
    patient = db.get(Patient, user.id)
    if body.trainingConsent != patient.training_consent:
        record(db, user, "training_consent.changed", user.id, trainingConsent=body.trainingConsent)
        patient.training_consent = body.trainingConsent
        db.commit()
    return account_view(db, user)


@router.get("/me/alert-email")
def get_alert_email(clinician=Depends(require_clinician)):
    return {"email": clinician.alert_email}


@router.put("/me/alert-email")
def set_alert_email(body: AlertEmailIn, clinician=Depends(require_clinician), db=Depends(get_db)):
    """Where their patients' unwell alerts are emailed. Lower-cased, so the same inbox isn't two addresses.
    It can't be cleared here: with none, alerts aren't emailed at all (admin can, if ever needed)."""
    email = body.email.strip().lower()
    if not EMAIL.fullmatch(email):
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "That doesn't look like an email address. Check it and try again.",
                       "invalid_email")
    if email != clinician.alert_email:
        # Both addresses: if alerts are ever sent somewhere unexpected, this shows when and by whom.
        record(db, clinician, "alert_email.changed", previous=clinician.alert_email, email=email)
        clinician.alert_email = email
        db.commit()
    return {"email": clinician.alert_email}


@router.post("/patients", status_code=HTTPStatus.CREATED)
def sign_up_patient(body: SignupIn, claims=Depends(get_claims), email=Depends(get_verified_email),
                    db=Depends(get_db)):
    check_new_patient(db, claims, "Clinician accounts can't use a patient code.")
    check_birth_year(body.birth_year, now())
    code = redeemable_code(db, body.referral_code, email)
    user = User(role="patient", first_name=body.first_name, cognito_sub=claims["sub"],
                participant_id=new_participant_id())
    db.add(user)
    try:
        db.flush()
        # Their clinician is whoever gave them the code.
        patient = Patient(user_id=user.id, clinician_id=code.clinician_id,
                          timezone=body.timezone or DEFAULT_TIMEZONE, birth_year=body.birth_year)
        db.add(patient)
        replace_care_team(db, patient, code.clinician_id)
        code.patient_id, code.redeemed_at = user.id, now()
        code.invite_email = None  # done with: the patient's own sign-in email is kept by Cognito
        record(db, user, "account.created", user.id, code=code.code)
        db.commit()
    except IntegrityError:
        # Lost a race: the same account signed up twice, or the code was redeemed meanwhile.
        db.rollback()
        raise ApiError(HTTPStatus.CONFLICT, "This account or code was just used. Please try again.",
                       "conflict") from None
    return account_view(db, user)


def check_new_patient(db, claims, clinician_message):
    """A patient sign-up needs a signed-in account that isn't a clinician and isn't set up yet."""
    if "clinician" in claims.get("cognito:groups", []):
        raise ApiError(HTTPStatus.FORBIDDEN, clinician_message, "wrong_role")
    if db.scalar(select(User.id).where(User.cognito_sub == claims["sub"])) is not None:
        raise ApiError(HTTPStatus.CONFLICT, "This account is already set up.", "already_registered")


@router.post("/patients/self", status_code=HTTPStatus.CREATED)
def sign_up_free(body: FreeSignupIn, request: Request, claims=Depends(get_claims), db=Depends(get_db)):
    """A free account: no code, no care team, and a starter plan from the self-check (self_guided.py).
    Cognito has already verified their email (it gives no token before that). Limited per address
    (ratelimit.py), as anyone can make one."""
    check_new_patient(db, claims, "Clinician accounts can't make a patient account.")
    check_birth_year(body.birth_year, now())
    if body.self_check.red_flags:
        # The app stops at "check with your doctor first" and never sends this; refused here too.
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "Please check with your doctor before exercising with "
                       "MoveMint.", "see_doctor_first")
    limit_signups(request)  # only now: refused attempts don't count against the address
    user = User(role="patient", first_name=body.first_name, cognito_sub=claims["sub"],
                participant_id=new_participant_id())
    db.add(user)
    try:
        db.flush()
        zone = body.timezone or DEFAULT_TIMEZONE
        db.add(Patient(user_id=user.id, clinician_id=None, timezone=zone, birth_year=body.birth_year, tier="free",
                       self_check=body.self_check.model_dump(), training_consent=body.training_consent))
        record(db, user, "account.created", user.id, tier="free", trainingConsent=body.training_consent)
        # patient_api's clock, so the plan starts on the same "today" as Today shows.
        make_starter_plan(db, user, body.self_check, patient_api.utcnow().astimezone(ZoneInfo(zone)).date())
        db.commit()
    except IntegrityError:
        db.rollback()  # the same account signed up twice at once
        raise ApiError(HTTPStatus.CONFLICT, "This account was just set up. Please sign in.", "conflict") from None
    return account_view(db, user)


@router.post("/me/referral-code")
def redeem_code(body: RedeemIn, user=Depends(require_patient), email=Depends(get_verified_email),
                db=Depends(get_db)):
    """A patient who already has an account joins the clinician who gave them this code: someone
    discharged coming back, or moving to another clinician. A discharged patient becomes active again;
    a paused one stays paused (their new clinician resumes them). The old clinician loses access."""
    patient = db.get(Patient, user.id)
    if patient.birth_year is None and body.birth_year is None:
        raise ApiError(HTTPStatus.BAD_REQUEST, "Type the year you were born.", "birth_year_needed")
    if body.birth_year is not None and patient.birth_year is None:
        check_birth_year(body.birth_year, now())
    code = redeemable_code(db, body.referral_code, email)
    joined_at = patient_api.utcnow()  # before this request's own events, so the care team sees them
    previous = patient.clinician_id
    if patient.birth_year is None:
        patient.birth_year = body.birth_year
        record(db, user, "birth_year.changed", user.id, previous=None, birthYear=body.birth_year)
    replace_care_team(db, patient, code.clinician_id)  # the old care team (and clinic) loses access
    was_free = patient.tier == "free"
    if was_free:
        patient.history_shared_since = None if body.share_history else joined_at
    patient.tier = "care_team"
    if patient.status == "discharged":
        patient.status, patient.status_changed_at, patient.status_reason = "active", now(), None
    code.patient_id, code.redeemed_at, code.invite_email = user.id, now(), None
    record(db, user, "code.redeemed", user.id, code=code.code,
           fromClinicianId=str(previous) if previous else None, toClinicianId=str(code.clinician_id),
           **({"shareHistory": body.share_history} if was_free else {}))
    db.commit()
    return account_view(db, user)


@router.post("/referral-codes", status_code=HTTPStatus.CREATED)
def create_code(body: CodeIn = CodeIn(), clinician=Depends(require_clinician), db=Depends(get_db)):
    code = make_code(db, clinician, body.days_valid)
    record(db, clinician, "code.created", code=code.code)
    db.commit()
    db.refresh(code)
    return code_view(code)


@router.get("/referral-codes")
def list_codes(clinician=Depends(require_clinician), db=Depends(get_db)):
    if forget_expired_invites(db):  # also done on a schedule; this keeps the list honest in between
        db.commit()
    rows = db.execute(select(ReferralCode, User).outerjoin(User, User.id == ReferralCode.patient_id)
                      .where(ReferralCode.clinician_id == clinician.id)
                      .order_by(ReferralCode.created_at.desc(), ReferralCode.code)).all()
    return [code_view(code, patient) for code, patient in rows]


@router.post("/referral-codes/{code}/expire")
def expire_code(code: str, clinician=Depends(require_clinician), db=Depends(get_db)):
    row = db.get(ReferralCode, normalize_code(code))
    if row is None or row.clinician_id != clinician.id:
        raise ApiError(HTTPStatus.NOT_FOUND, "No such code.", "not_found")
    if row.redeemed_at is not None:
        raise ApiError(HTTPStatus.CONFLICT, "This code was already used, so it can't be expired.", "code_used")
    if aware(row.expires_at) > now():
        row.expires_at = now()
        record(db, clinician, "code.expired", code=row.code)
    row.invite_email = None  # a cancelled invite forgets who it was sent to
    db.commit()
    return code_view(row)
