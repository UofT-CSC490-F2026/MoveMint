"""Patient endpoints that replace the frontend's mocks (build step 4).

  GET    /api/today                   today's plan with done / next / later / locked (replaces getToday)
  POST   /api/results                 save a finished exercise                (replaces saveExerciseResult)
  POST   /api/alerts/unwell           "I feel unwell"                         (replaces reportUnwell)
  GET    /api/me/emergency-contact    the patient's emergency contact, or null
  PUT    /api/me/emergency-contact    set it
  DELETE /api/me/emergency-contact    remove it
  GET    /api/me/timezone             the time zone "today" is worked out in (clinicians: their own)
  PUT    /api/me/timezone             change it (patients and clinicians; see set_timezone)
  GET    /api/me/progress?days=28     day by day: planned, done, unwell; totals; per exercise

Requests and responses use the frontend's camelCase names (exerciseId, stoppedEarly...), so each mock in
frontend/src/api/index.js switches to its endpoint without reshaping data. "Today" is the patient's
calendar day in their time zone (patients.timezone), not the server's.

An exercise without an approved baseline (baselines.py) is "locked": it shows in today's plan, but saving a
result for it is refused (403 needs_baseline) until the clinician has introduced it in clinic.

Each plan item carries its prescription (prescription_view): target per set (and per side), sets, side,
position, load, rest and days of the week. Today lists only the items scheduled for that day, and
progress counts an exercise as planned only on its days.
"""

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from http import HTTPStatus
import re
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel
from sqlalchemy import or_, select

from .audit import record
from .baselines import current_baselines, introduced_since, require_baseline
from .deps import ApiError, get_current_user, get_db, require_patient
from .notify import SEND_BUDGET, alert_view, contact_reachable, deliver, get_sender, queue_unwell_alerts
from .models import (DAYS, DEFAULT_TIMEZONE, MAX_SETS, Alert, ExerciseResult, Patient, PlanChange, PlanItem, Session, UnwellReport,
                     User, known_timezone)

router = APIRouter(prefix="/api")

EXERCISE_ID = r"^[a-z0-9_]{1,64}$"
PHONE = re.compile(r"^[0-9+()\-.\s]{7,32}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")  # as accounts.EMAIL (which imports this module)


def utcnow():
    """The clock, in one place so tests can move it."""
    return datetime.now(timezone.utc)


def as_utc(value):
    """Postgres returns aware datetimes; SQLite returns naive ones in UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def day_bounds(day, tz):
    """[start, end) of a calendar day in the patient's zone, in UTC."""
    start = datetime.combine(day, time.min, tzinfo=tz)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def shared_since(patient):
    """When the care team's view of this patient's history begins (UTC), or None for all of it: a free account
    that joined a clinician with "Start fresh" shares only from the moment they joined (accounts.py redeem_code).
    Every clinician view of results, unwell reports, progress, trends, sessions and the audit log starts here
    (planned/done counts from the start of that day, progress_view); the patient's own views don't."""
    if patient is None or patient.history_shared_since is None:
        return None
    return as_utc(patient.history_shared_since)


# ---------------------------------------------------------------------------------------- request bodies

class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class Side(CamelModel):
    side: Literal["left", "right"] | None = None
    reps: int = Field(0, ge=0, le=1000)
    seconds: float = Field(0, ge=0, le=3600)


class Target(CamelModel):
    reps: int | None = Field(None, ge=1, le=1000)
    seconds: int | None = Field(None, ge=1, le=3600)


class SetIn(CamelModel):
    set: int = Field(ge=1, le=MAX_SETS)
    sides: list[Side] = Field(min_length=1, max_length=2)


class PlanRef(CamelModel):
    # Either the plan item's id (from GET /api/today) or its position in today's plan (what the
    # frontend has called planIndex). Neither: an exercise done on top of the plan.
    plan_item_id: int | None = None
    plan_index: int | None = Field(None, ge=0)


class RepEntry(CamelModel):
    rep: int = Field(ge=1, le=1000)
    at_ms: int = Field(ge=0, le=24 * 3600 * 1000)
    duration_ms: int = Field(ge=0, le=24 * 3600 * 1000)


class FeedbackEntry(CamelModel):
    at_ms: int = Field(ge=0, le=24 * 3600 * 1000)
    text: str = Field(min_length=1, max_length=200)
    tone: Literal["good", "adjust", "stop"]


class CoachingEntry(CamelModel):
    """A cue the patient actually received, not an untrusted form label."""

    text: str = Field(min_length=1, max_length=350)
    rep_index: int = Field(ge=0, le=1000)
    latency_ms: int = Field(ge=0, le=5 * 60000)


class IncompleteEntry(CamelModel):
    """An attempt the classifier didn't count, and the cue the patient heard for it (if one was spoken)."""

    rep_index: int = Field(ge=0, le=1000)
    at_ms: int = Field(ge=0, le=24 * 3600 * 1000)
    cue: str | None = Field(None, min_length=1, max_length=350)
    issue: str | None = Field(None, pattern=r"^[a-z_]{1,40}$")


class LiveSummary(CamelModel):
    """What the browser saw during a camera session (frontend lib/session/liveSession.js summary())."""

    version: Literal[1]
    recording_id: str | None = Field(None, max_length=64)
    calibration_ms: int | None = Field(None, ge=0, le=60000)
    live_reps: int = Field(0, ge=0, le=1000)
    reps: list[RepEntry] = Field(default_factory=list, max_length=1000)
    feedback: list[FeedbackEntry] = Field(default_factory=list, max_length=1000)
    coaching: list[CoachingEntry] = Field(default_factory=list, max_length=1000)  # older apps; not shown
    incomplete: list[IncompleteEntry] = Field(default_factory=list, max_length=1000)


class ResultIn(PlanRef):
    exercise_id: str = Field(pattern=EXERCISE_ID)
    kind: Literal["reps", "hold"]
    mode: Literal["manual", "live"]
    target: Target | None = None
    # Set by set (newer apps), or only the totals per side. With sets, sides is worked out from them.
    sets: list[SetIn] | None = Field(None, min_length=1, max_length=MAX_SETS)
    sides: list[Side] | None = Field(None, min_length=1, max_length=2)
    stopped_early: bool = False
    started_at: datetime | None = None
    ended_at: datetime | None = None
    feeling: Literal["easy", "just_right", "hard"] | None = None
    session_id: str | None = Field(None, max_length=64)
    recording_id: str | None = Field(None, max_length=64)
    live_summary: LiveSummary | None = None

    @model_validator(mode="after")
    def _sets_or_sides(self):
        if self.sets is None and self.sides is None:
            raise ValueError("send sets, or sides")
        if self.sets is not None:
            numbers = [entry.set for entry in self.sets]
            if numbers != list(range(1, len(numbers) + 1)):
                raise ValueError("sets must be numbered 1, 2, 3... in order")
            self.sides = side_totals(self.sets)
        return self


def side_totals(sets):
    """Each side's reps and seconds over all sets, in the order the sides first appear."""
    totals = {}
    for entry in sets:
        for side in entry.sides:
            total = totals.setdefault(side.side, Side(side=side.side))
            total.reps += side.reps
            total.seconds += side.seconds
    return list(totals.values())


class UnwellIn(PlanRef):
    exercise_id: str | None = Field(None, pattern=EXERCISE_ID)
    sides: list[Side] | None = Field(None, max_length=2)
    note: str | None = Field(None, max_length=500)


class FallIn(UnwellIn):
    event_id: UUID
    resolution: Literal["requested_help", "unanswered"]
    # Explicit opt-in on this session's safety screen, independent of notifyWhenUnwell.
    notify_contact: bool = False


class EmergencyContactIn(CamelModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str = Field(min_length=1, max_length=32)
    relationship: str | None = Field(None, max_length=50)
    # Where alerts to them are emailed. Left out or empty: they have no email address.
    email: str | None = Field(None, max_length=254)
    # Tell them (by email, or text) when I report feeling unwell. Left out: unchanged (off for a new contact).
    notify_when_unwell: bool | None = None

    @field_validator("name", "relationship")
    @classmethod
    def _strip(cls, value):
        return value.strip() if value is not None else value

    @field_validator("email")
    @classmethod
    def _email(cls, value):
        return (value or "").strip() or None

    @field_validator("name")
    @classmethod
    def _not_blank(cls, value):
        if not value:
            raise ValueError("name is empty")
        return value

    @field_validator("phone")
    @classmethod
    def _phone(cls, value):
        value = value.strip()
        digits = sum(ch.isdigit() for ch in value)
        if not PHONE.fullmatch(value) or not 7 <= digits <= 15:
            raise ValueError("phone should be 7 to 15 digits, e.g. 416-555-0142")
        return value


class TimezoneIn(CamelModel):
    timezone: str = Field(min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value):
        if not known_timezone(value):
            raise ValueError("timezone must be an IANA name such as America/Toronto")
        return value


# ------------------------------------------------------------------------------------------------ helpers

def get_patient(user=Depends(require_patient), db=Depends(get_db)):
    """(user, patients row). Creates the row for patients made before it existed."""
    patient = db.get(Patient, user.id)
    if patient is None:
        patient = Patient(user_id=user.id)
        db.add(patient)
        db.commit()
    return user, patient


def active_items(db, patient_id, first, last=None):
    """Plan items active on any day from first to last (inclusive), in plan order."""
    last = last or first
    return list(db.scalars(
        select(PlanItem)
        .where(PlanItem.patient_id == patient_id, PlanItem.start_date <= last,
               or_(PlanItem.end_date.is_(None), PlanItem.end_date >= first))
        .order_by(PlanItem.position, PlanItem.id)))


def is_active(item, day):
    return item.start_date <= day and (item.end_date is None or item.end_date >= day)


def is_scheduled(item, day):
    """In the plan that day and on one of its days of the week (no days chosen = every day)."""
    return is_active(item, day) and (not item.days_of_week or DAYS[day.weekday()] in item.days_of_week)


def scheduled_items(db, patient_id, day):
    """Today's plan: the items scheduled for this day, in plan order."""
    return [item for item in active_items(db, patient_id, day) if is_scheduled(item, day)]


def target_view(item):
    return {"reps": item.target_reps} if item.target_reps is not None else {"seconds": item.target_seconds}


def prescription_view(item):
    """What the clinician prescribed, as the API shows it. target is per set (and per side when the
    exercise is done on each side); side null = both sides; daysOfWeek null = every day."""
    return {"target": target_view(item), "sets": item.sets, "side": item.side, "position": item.body_position,
            "load": item.load, "restSeconds": item.rest_seconds, "daysOfWeek": item.days_of_week}


def prescription_snapshot(item):
    """Saved with a result, so its history stays right after the plan changes: the target plus whatever
    else was prescribed, e.g. {"reps": 10, "sets": 2, "side": "left", "load": {...}}."""
    snapshot = {**target_view(item), "sets": item.sets}
    for key, value in (("side", item.side), ("position", item.body_position), ("load", item.load),
                       ("restSeconds", item.rest_seconds), ("daysOfWeek", item.days_of_week)):
        if value is not None:
            snapshot[key] = value
    return snapshot


def result_view(result):
    return {
        "id": result.id, "exerciseId": result.exercise_id, "kind": result.kind, "mode": result.mode,
        "target": result.target, "sets": result.sets, "sides": result.sides, "stoppedEarly": result.stopped_early,
        "startedAt": as_utc(result.started_at), "endedAt": as_utc(result.ended_at), "feeling": result.feeling,
        "sessionId": result.session_id, "recordingId": result.recording_id, "liveSummary": result.live_summary,
        "savedAt": as_utc(result.created_at),
    }


def contact_view(patient):
    if not patient.emergency_contact_name:
        return None
    return {"name": patient.emergency_contact_name, "phone": patient.emergency_contact_phone,
            "relationship": patient.emergency_contact_relationship, "email": patient.emergency_contact_email,
            "notifyWhenUnwell": bool(patient.notify_contact_when_unwell)}


def today_view(db, user, patient, now):
    """Same shape as frontend/src/mocks/today.js: the first item not done is "next", the rest "later".

    Items without a baseline are locked: the care team shows each exercise first.
    """
    tz = ZoneInfo(patient.timezone)
    day = now.astimezone(tz).date()
    if patient.status != "active":  # paused or discharged: nothing to do, and Today says why
        return {"date": day.isoformat(), "timezone": patient.timezone, "patient": {"firstName": user.first_name},
                "plan": [], "programme": {"status": patient.status, "message": STATUS_MESSAGES[patient.status]}}
    items = scheduled_items(db, user.id, day)
    start, end = day_bounds(day, tz)
    results = db.scalars(
        select(ExerciseResult)
        .where(ExerciseResult.patient_id == user.id, ExerciseResult.plan_item_id.in_([i.id for i in items]),
               ExerciseResult.created_at >= start, ExerciseResult.created_at < end)
        .order_by(ExerciseResult.created_at, ExerciseResult.id))
    latest = {result.plan_item_id: result for result in results}  # the last one counts
    introduced = current_baselines(db, user.id)
    plan, next_given = [], False
    for item in items:
        result = latest.get(item.id)
        if result is not None:
            status = "done"
        elif item.exercise_id not in introduced:
            status = "locked"
        elif not next_given:
            status, next_given = "next", True
        else:
            status = "later"
        entry = {"id": item.id, "exerciseId": item.exercise_id, **prescription_view(item),
                 "minutes": item.minutes, "status": status}
        if result is not None:
            entry["result"] = result_view(result)
        plan.append(entry)
    return {"date": day.isoformat(), "timezone": patient.timezone,
            "patient": {"firstName": user.first_name}, "plan": plan, "planChange": recent_plan_change(db, user.id, day)}


# Today mentions a plan change for this long after it starts, so a patient who skips a few days still sees it.
PLAN_CHANGE_SHOWN_DAYS = 7


def recent_plan_change(db, patient_id, day):
    """The latest plan change that has started, if it started in the last week: {id, startDate, changedAt,
    by: {firstName} | null, first: true when it was their first plan}. None otherwise. The app shows it
    until the patient says "Got it" (remembered on their device, by id)."""
    change = db.scalar(select(PlanChange).where(
        PlanChange.patient_id == patient_id, PlanChange.start_date <= day,
        PlanChange.start_date > day - timedelta(days=PLAN_CHANGE_SHOWN_DAYS))
        .order_by(PlanChange.start_date.desc(), PlanChange.created_at.desc(), PlanChange.id.desc()).limit(1))
    if change is None:
        return None
    author = db.get(User, change.author_id) if change.author_id else None
    first = db.scalar(select(PlanChange.id).where(PlanChange.patient_id == patient_id, PlanChange.id < change.id)
                      .limit(1)) is None
    return {"id": change.id, "startDate": change.start_date.isoformat(), "changedAt": as_utc(change.created_at),
            "by": {"firstName": author.first_name} if author else None, "first": first}


STATUS_MESSAGES = {
    "paused": "Your programme is paused. Your care team will let you know when to start again.",
    "discharged": "You have finished your programme with your care team.",
}


def require_active(patient):
    """Paused or discharged patients don't exercise in the app (lifecycle.py); unwell reports still work."""
    if patient.status != "active":
        raise ApiError(HTTPStatus.FORBIDDEN, STATUS_MESSAGES[patient.status], f"programme_{patient.status}")


def resolve_plan_item(db, user, patient, ref, now, *, strict):
    """The plan item a request points at, or None. strict=False never raises (unwell reports)."""
    if ref.plan_item_id is not None:
        item = db.get(PlanItem, ref.plan_item_id)
        if item is None or item.patient_id != user.id:
            if strict:
                raise ApiError(HTTPStatus.NOT_FOUND, "That exercise isn't in your plan.", "unknown_plan_item")
            return None
        return item
    if ref.plan_index is not None:
        day = now.astimezone(ZoneInfo(patient.timezone)).date()
        items = scheduled_items(db, user.id, day)  # the same list, in the same order, as GET /api/today
        if ref.plan_index >= len(items):
            if strict:
                raise ApiError(HTTPStatus.BAD_REQUEST, "That exercise isn't in today's plan.", "unknown_plan_item")
            return None
        return items[ref.plan_index]
    return None


# -------------------------------------------------------------------------------------------- endpoints

@router.get("/today")
def get_today(context=Depends(get_patient), db=Depends(get_db)):
    user, patient = context
    return today_view(db, user, patient, utcnow())


@router.post("/results", status_code=HTTPStatus.CREATED)
def save_result(body: ResultIn, context=Depends(get_patient), db=Depends(get_db)):
    """Saves one finished exercise and returns today's plan, updated (like the mock)."""
    user, patient = context
    require_active(patient)
    now = utcnow()
    item = resolve_plan_item(db, user, patient, body, now, strict=True)
    if item is not None and item.exercise_id != body.exercise_id:
        raise ApiError(HTTPStatus.BAD_REQUEST, "That result is for a different exercise.", "wrong_exercise")
    require_baseline(db, user.id, body.exercise_id)
    if body.session_id is not None:
        session = db.scalar(select(Session).where(Session.session_id == body.session_id))
        if session is None or session.participant_id != user.participant_id:
            raise ApiError(HTTPStatus.BAD_REQUEST, "That camera session wasn't found.", "unknown_session")
    session_id = body.session_id
    if session_id is None and body.recording_id is not None:
        # The upload may have arrived after the browser stopped waiting for it: link it now.
        session_id = db.scalar(select(Session.session_id).where(Session.session_id == body.recording_id,
                                                                Session.participant_id == user.participant_id))
    db.add(ExerciseResult(
        patient_id=user.id, plan_item_id=item.id if item else None, exercise_id=body.exercise_id,
        kind=body.kind, mode=body.mode,
        # The prescription as it is now, from the plan (the app's copy may be out of date).
        target=prescription_snapshot(item) if item else (body.target.model_dump(exclude_none=True) if body.target else None),
        sides=[side.model_dump() for side in body.sides], stopped_early=body.stopped_early,
        sets=[entry.model_dump() for entry in body.sets] if body.sets else None,
        feeling=body.feeling, session_id=session_id, started_at=body.started_at, ended_at=body.ended_at,
        recording_id=body.recording_id or body.session_id,
        live_summary=body.live_summary.model_dump(by_alias=True) if body.live_summary else None,
        created_at=now,
    ))
    db.commit()
    return today_view(db, user, patient, now)


@router.post("/alerts/fall", status_code=HTTPStatus.CREATED)
def report_fall(body: FallIn, context=Depends(get_patient), db=Depends(get_db), sender=Depends(get_sender)):
    return report_unwell(body, context, db, sender)


def safety_report_response(db, report, user, patient, alerts):
    clinician = db.get(User, patient.clinician_id) if patient.clinician_id else None
    return {"id": report.id, "reportedAt": as_utc(report.reported_at),
            "alertSent": any(a.status == "sent" for a in alerts),
            "alerts": [alert_view(a) for a in alerts],
            "careTeam": {"clinicianFirstName": clinician.first_name} if clinician else None,
            "emergencyContact": contact_view(patient)}


@router.post("/alerts/unwell", status_code=HTTPStatus.CREATED)
def report_unwell(body: UnwellIn, context=Depends(get_patient), db=Depends(get_db), sender=Depends(get_sender)):
    """Always saved, even if the plan reference is out of date: a safety report must never be lost.

    Then alerts go out (notify.py): an email to their clinician, and a message (email, or text when texts
    are on) to their emergency contact if they agreed. A contact who can't be reached is skipped, never refused. alertSent is true only if at least one really went out; alerts says each one's status.
    A failure to send never fails the report.
    """
    user, patient = context
    fall = isinstance(body, FallIn)
    if fall:
        # Serialize this patient's reports so concurrent retries cannot both insert.
        db.execute(select(Patient).where(Patient.user_id == user.id).with_for_update()).scalar_one()
        existing = db.scalar(select(UnwellReport).where(
            UnwellReport.patient_id == user.id,
            UnwellReport.details["event_id"].as_string() == str(body.event_id),
            UnwellReport.details["kind"].as_string() == "suspected_fall"))
        if existing:
            alerts = list(db.scalars(select(Alert).where(Alert.unwell_report_id == existing.id)))
            return safety_report_response(db, existing, user, patient, alerts)
    now = utcnow()
    item = resolve_plan_item(db, user, patient, body, now, strict=False)
    details = {key: value for key, value in {
        "sides": [side.model_dump() for side in body.sides] if body.sides else None,
        "note": body.note,
        "planIndex": body.plan_index,
    }.items() if value is not None}
    if fall:
        details.update(kind="suspected_fall", event_id=str(body.event_id), resolution=body.resolution,
                       notify_contact=body.notify_contact)
    report = UnwellReport(patient_id=user.id, plan_item_id=item.id if item else None,
                          exercise_id=body.exercise_id or (item.exercise_id if item else None),
                          details=details or None, reported_at=now)
    db.add(report)
    db.flush()
    record(db, user, "fall.reported" if fall else "unwell.reported", user.id, reportId=report.id)
    alerts = queue_unwell_alerts(db, report, user, patient, sms_enabled=sender.sms_enabled)
    db.commit()
    deliver(db, alerts, sender, now, budget=SEND_BUDGET)
    return safety_report_response(db, report, user, patient, alerts)


@router.get("/me/emergency-contact")
def get_emergency_contact(context=Depends(get_patient)):
    return contact_view(context[1])


@router.put("/me/emergency-contact")
def set_emergency_contact(body: EmergencyContactIn, context=Depends(get_patient), db=Depends(get_db),
                          sender=Depends(get_sender)):
    from .accounts import mask_email  # here to avoid an import cycle

    user, patient = context
    if body.email is not None and not EMAIL.fullmatch(body.email):
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "That doesn't look like an email address. Check it and "
                       "try again.", "invalid_email")
    patient.emergency_contact_name = body.name
    patient.emergency_contact_phone = body.phone
    patient.emergency_contact_relationship = body.relationship or None
    patient.emergency_contact_email = body.email
    if body.notify_when_unwell is not None:
        patient.notify_contact_when_unwell = body.notify_when_unwell
    if patient.notify_contact_when_unwell and not contact_reachable(patient, sender.sms_enabled):
        db.rollback()
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, f"Add an email address for {body.name} so we can tell "
                       "them, or turn this off.", "contact_email_needed")
    record(db, user, "contact.changed", user.id, notifyWhenUnwell=bool(patient.notify_contact_when_unwell),
           email=mask_email(body.email) if body.email else None)
    db.commit()
    return contact_view(patient)


@router.delete("/me/emergency-contact")
def delete_emergency_contact(context=Depends(get_patient), db=Depends(get_db)):
    _, patient = context
    patient.emergency_contact_name = patient.emergency_contact_phone = None
    patient.emergency_contact_relationship = patient.emergency_contact_email = None
    patient.notify_contact_when_unwell = False  # a new contact must be agreed to again
    record(db, context[0], "contact.removed", context[0].id)
    db.commit()
    return None


@router.get("/me/timezone")
def get_timezone(user=Depends(get_current_user), db=Depends(get_db)):
    """Patients: the zone their days follow. Clinicians: the zone their alert emails tell the time in."""
    if user.role == "patient":
        return {"timezone": get_patient(user, db)[1].timezone}
    return {"timezone": user.timezone or DEFAULT_TIMEZONE}


@router.put("/me/timezone")
def set_timezone(body: TimezoneIn, user=Depends(get_current_user), db=Depends(get_db)):
    """Patients: past results keep their exact time; only which calendar day they count for follows the
    new zone. Clinicians: the times in their alert emails."""
    if user.role == "patient":
        patient = get_patient(user, db)[1]
        patient.timezone = body.timezone
        record(db, user, "timezone.changed", user.id, timezone=body.timezone)
    else:
        user.timezone = body.timezone
        record(db, user, "timezone.changed", timezone=body.timezone)
    db.commit()
    return {"timezone": body.timezone}


@router.get("/me/progress")
def get_progress(days: int = Query(28, ge=1, le=365), context=Depends(get_patient), db=Depends(get_db)):
    """Planned vs done, day by day, newest last. Days with nothing planned say so (planned 0), and
    nothing is filled in for days with no data. An exercise counts as planned only on its days of the
    week, and only from the day it was introduced in clinic: before that it was locked, so it couldn't
    be done. One done on another day counts as extra."""
    user, patient = context
    return progress_view(db, user, patient, days, utcnow())


def best_set_view(result):
    """{"value", "unit", "at"}: the most reps (or seconds held) in one set on one side of a saved result."""
    unit = "seconds" if result.kind == "hold" else "reps"
    sets = [entry.get("sides") or [] for entry in result.sets] if result.sets else [result.sides or []]
    value = max((side.get(unit, 0) for sides in sets for side in sides), default=0)
    return {"value": value, "unit": unit, "at": as_utc(result.created_at)}


def progress_view(db, user, patient, days, now, since=None):
    """The /api/me/progress body for one patient; clinicians' views reuse it, with since = shared_since(patient):
    nothing before it shows, and days before its day have nothing planned. The planned/done/extra counts of
    its own day include that whole day (so exercise done that morning isn't shown as missed), but which
    exercises, the unwell reports and the last activity start at `since` itself."""
    tz = ZoneInfo(patient.timezone)
    last = now.astimezone(tz).date()
    first = last - timedelta(days=days - 1)
    start, _ = day_bounds(first, tz)
    since_day = as_utc(since).astimezone(tz).date() if since is not None else None
    counted_from = max(start, day_bounds(since_day, tz)[0]) if since is not None else start
    shown_from = max(start, since) if since is not None else start
    _, end = day_bounds(last, tz)
    items = active_items(db, user.id, first, last)
    counted = list(db.scalars(
        select(ExerciseResult)
        .where(ExerciseResult.patient_id == user.id, ExerciseResult.created_at >= counted_from,
               ExerciseResult.created_at < end)
        .order_by(ExerciseResult.created_at, ExerciseResult.id)))
    results = [r for r in counted if as_utc(r.created_at) >= shown_from]
    reports = list(db.scalars(select(UnwellReport.reported_at).where(
        UnwellReport.patient_id == user.id, UnwellReport.reported_at >= shown_from, UnwellReport.reported_at < end)))

    local_day = lambda moment: as_utc(moment).astimezone(tz).date()  # noqa: E731
    results_by_day = defaultdict(list)
    for result in counted:
        results_by_day[local_day(result.created_at)].append(result)
    unwell_by_day = Counter(local_day(moment) for moment in reports)
    introduced = introduced_since(db, user.id, tz)

    day_rows = []
    for offset in range(days):
        day = first + timedelta(days=offset)
        planned_ids = {item.id for item in items
                       if is_scheduled(item, day) and introduced.get(item.exercise_id, date.max) <= day
                       and (since_day is None or day >= since_day)}
        done_ids = {r.plan_item_id for r in results_by_day[day] if r.plan_item_id in planned_ids}
        extra = sum(1 for r in results_by_day[day] if r.plan_item_id not in planned_ids)
        day_rows.append({"date": day.isoformat(), "planned": len(planned_ids), "done": len(done_ids),
                         "extra": extra, "unwell": unwell_by_day[day]})

    planned = sum(row["planned"] for row in day_rows)
    done = sum(row["done"] for row in day_rows)
    by_exercise = {}
    for result in results:
        entry = by_exercise.setdefault(result.exercise_id, {
            "exerciseId": result.exercise_id, "times": 0, "totalReps": 0, "totalSeconds": 0,
            "lastDoneAt": None, "feelings": {"easy": 0, "just_right": 0, "hard": 0}})
        entry["times"] += 1
        entry["totalReps"] += sum(side.get("reps", 0) for side in result.sides)
        entry["totalSeconds"] += sum(side.get("seconds", 0) for side in result.sides)
        entry["lastDoneAt"] = as_utc(result.created_at)
        if result.feeling:
            entry["feelings"][result.feeling] += 1
    # "Now vs when you started": the most in one set (on one side) in their very first result for this
    # exercise (any time, not only in this window) and in their latest. Only shown when they differ in time.
    for exercise_id, entry in by_exercise.items():
        ordered = select(ExerciseResult).where(ExerciseResult.patient_id == user.id,
                                               ExerciseResult.exercise_id == exercise_id,
                                               *([ExerciseResult.created_at >= since] if since is not None else []))
        first_result = db.scalars(ordered.order_by(ExerciseResult.created_at, ExerciseResult.id).limit(1)).first()
        latest_result = db.scalars(ordered.order_by(ExerciseResult.created_at.desc(), ExerciseResult.id.desc())
                                   .limit(1)).first()
        entry["firstBest"] = best_set_view(first_result)
        entry["latestBest"] = best_set_view(latest_result) if latest_result.id != first_result.id else None
    last_activity = db.scalar(select(ExerciseResult.created_at).where(
        ExerciseResult.patient_id == user.id, *([ExerciseResult.created_at >= since] if since is not None else []))
                              .order_by(ExerciseResult.created_at.desc()).limit(1))
    return {
        "from": first.isoformat(), "to": last.isoformat(), "timezone": patient.timezone,
        "days": day_rows,
        "totals": {"planned": planned, "done": done, "adherence": round(done / planned, 3) if planned else None,
                   "activeDays": sum(1 for row in day_rows if row["done"] or row["extra"]),
                   "unwellReports": sum(row["unwell"] for row in day_rows)},
        "byExercise": sorted(by_exercise.values(), key=lambda entry: entry["exerciseId"]),
        "lastActivityAt": as_utc(last_activity),
    }
