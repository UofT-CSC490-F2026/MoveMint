"""Clinician endpoints (build step 6). Which patients a clinician sees, and what they may change, is decided
by access.py (care teams; heads see their whole clinic). Anyone else's patient is a 404, so the API doesn't
reveal who exists.

  GET /api/patients                    visible patients, the ones needing attention first, with the reasons,
                                       and adherence this week vs last (trend: up / down / steady)
  GET /api/patients/{id}?days=28       one patient: plan, progress, recent results and unwell reports
  PUT /api/patients/{id}/plan          a new plan from a date (today or later) onward, each item with its
                                       prescription: sets, side, position, load, rest and days of the week
  POST /api/patients/{id}/unwell-reports/{report_id}/acknowledge
                                       mark an unwell report as seen (the "Felt unwell" flag stays until then)
  GET  /api/patients/{id}/notes        clinicians' notes on the patient, newest first
  POST /api/patients/{id}/notes        add a note (notes are never edited or deleted)
  GET  /api/patients/{id}/plan/history every saved plan change: who, when, from which day, the new plan

Responses use camelCase like the patient endpoints. Times are ISO 8601 in UTC; days are the
patient's calendar days in their own time zone.
"""

from datetime import date, timedelta
from http import HTTPStatus
from typing import Literal
import uuid
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import Field, field_validator, model_validator
from sqlalchemy import func, select

from .access import access_for, main_clinician_id, patient_for, visible_patients
from .audit import record
from .baselines import baselines_overview, current_baselines
from .birth_year import age
from .deps import ApiError, get_db, require_clinician
from .exercises import EXERCISES, target_key
from .models import (DAYS, MAX_REST_SECONDS, MAX_SETS, Alert, CareTeamMember, ClinicianNote, ExerciseResult, Patient, PlanChange, PlanItem, Session, UnwellReport,
                     User)
from .notify import alert_view
from . import patient_api
from .patient_api import (EXERCISE_ID, CamelModel, Target, active_items, as_utc, contact_view, prescription_view,
                          progress_view, result_view, shared_since)

router = APIRouter(prefix="/api")

# Who needs attention, most urgent first, so the dashboard can say exactly why someone is near the top.
# "unwell" = any unwell report their clinician hasn't acknowledged yet, however old; "needs_baseline" =
# an exercise in today's plan hasn't been introduced in clinic yet (so it's locked at home); the others
# are rules over the last 7 days.
ATTENTION_WINDOW_DAYS = 7
LOW_ADHERENCE = 0.5
# A patient's first month: they're still settling in, so they're tagged "new" and the adherence rules
# (no_activity, low_adherence) wait until it's over. Safety and setup reasons still show.
NEW_PATIENT_DAYS = 30
REASONS = ("possible_fall", "unwell", "needs_baseline", "no_activity", "low_adherence", "no_plan", "new")
# Week-over-week: adherence this week vs the week before, "up"/"down" when it moved by at least this much.
TREND_STEP = 0.1


def week_before(db, user, patient, now):
    """{planned, done, adherence} for the 7 days before the last 7."""
    days = progress_view(db, user, patient, 2 * ATTENTION_WINDOW_DAYS, now,
                         shared_since(patient))["days"][:ATTENTION_WINDOW_DAYS]
    planned = sum(day["planned"] for day in days)
    done = sum(day["done"] for day in days)
    return {"planned": planned, "done": done, "adherence": round(done / planned, 3) if planned else None}


def trend(this_week, last_week):
    """"up", "down", "steady", or None when either week had nothing planned (no fair comparison)."""
    if this_week is None or last_week is None:
        return None
    change = this_week - last_week
    return "up" if change >= TREND_STEP else "down" if change <= -TREND_STEP else "steady"


def is_new(user, now):
    """Joined less than NEW_PATIENT_DAYS ago."""
    joined = as_utc(user.created_at)
    return joined is not None and now - joined < timedelta(days=NEW_PATIENT_DAYS)


def attention(progress, has_plan, unacknowledged, locked=0, new=False):
    """Reasons (most urgent first) from a 7-day progress view, the count of unacknowledged reports,
    the number of today's exercises still waiting for a baseline, and whether they're in their first month."""
    totals = progress["totals"]
    reasons = []
    if unacknowledged:
        reasons.append("unwell")
    if locked:
        reasons.append("needs_baseline")
    if new:
        pass  # adherence rules start after the first month
    elif has_plan and totals["planned"] and totals["activeDays"] == 0:  # locked-only plans can't be done yet
        reasons.append("no_activity")
    elif totals["adherence"] is not None and totals["adherence"] < LOW_ADHERENCE:
        reasons.append("low_adherence")
    if not has_plan:
        reasons.append("no_plan")
    if new:
        reasons.append("new")
    return reasons


def shared_reports(patient_id, since):
    """The patient's unwell reports the care team may see (shared_since)."""
    return (UnwellReport.patient_id == patient_id,
            *([UnwellReport.reported_at >= since] if since is not None else []))


def unacknowledged_count(db, patient_id, since=None):
    return db.scalar(select(func.count()).select_from(UnwellReport)
                     .where(*shared_reports(patient_id, since), UnwellReport.acknowledged_at.is_(None)))


def safety_reasons(db, patient_id, reasons, since=None):
    if "unwell" in reasons and db.scalar(select(UnwellReport.id).where(
            *shared_reports(patient_id, since), UnwellReport.acknowledged_at.is_(None),
            UnwellReport.details["kind"].as_string() == "suspected_fall").limit(1)):
        return ["possible_fall" if reason == "unwell" else reason for reason in reasons]
    return reasons


def report_view(report, acknowledger=None, alerts=()):
    return {"id": report.id, "reportedAt": as_utc(report.reported_at), "exerciseId": report.exercise_id,
            "planItemId": report.plan_item_id, "details": report.details,
            "acknowledgedAt": as_utc(report.acknowledged_at),
            "acknowledgedBy": {"id": str(acknowledger.id), "firstName": acknowledger.first_name} if acknowledger else None,
            "alerts": [alert_view(a) for a in alerts]}


def alerts_by_report(db, report_ids):
    rows = db.scalars(select(Alert).where(Alert.unwell_report_id.in_(report_ids)).order_by(Alert.id)) if report_ids else []
    grouped = {}
    for alert in rows:
        grouped.setdefault(alert.unwell_report_id, []).append(alert)
    return grouped


def authors(db, rows, attribute="author_id"):
    """{user id: User} for the people who wrote these rows, in one query."""
    ids = {getattr(row, attribute) for row in rows if getattr(row, attribute)}
    return {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


def person(user):
    return {"id": str(user.id), "firstName": user.first_name} if user else None


def note_view(note, author):
    return {"id": note.id, "body": note.body, "createdAt": as_utc(note.created_at), "author": person(author)}


def change_view(change, author, starter=False):
    """starter: the free account's starter plan (self_guided.py), not a clinician's; author is null then."""
    return {"id": change.id, "startDate": change.start_date.isoformat(), "items": change.items,
            "createdAt": as_utc(change.created_at), "author": person(author), "starter": starter}


def recent_notes(db, patient_id, limit):
    rows = list(db.scalars(select(ClinicianNote).where(ClinicianNote.patient_id == patient_id)
                           .order_by(ClinicianNote.created_at.desc(), ClinicianNote.id.desc()).limit(limit)))
    names = authors(db, rows)
    return [note_view(row, names.get(row.author_id)) for row in rows]


def recent_changes(db, patient_id, limit):
    rows = list(db.scalars(select(PlanChange).where(PlanChange.patient_id == patient_id)
                           .order_by(PlanChange.created_at.desc(), PlanChange.id.desc()).limit(limit)))
    names = authors(db, rows)
    # A free account's first plan is its starter plan, made with no author (self_guided.py).
    patient = db.get(Patient, patient_id)
    first = db.scalar(select(func.min(PlanChange.id)).where(PlanChange.patient_id == patient_id))
    started_free = patient is not None and patient.self_check is not None
    return [change_view(row, names.get(row.author_id),
                        starter=started_free and row.id == first and row.author_id is None) for row in rows]


def locked_count(db, patient_id, items):
    introduced = current_baselines(db, patient_id)
    return len({item.exercise_id for item in items} - set(introduced))


def measured_view(summary):
    """The pipeline's measures for one uploaded session, each rep next to the patient's baseline as it was
    when the session was processed. None if the session hasn't arrived."""
    if not summary:
        return None
    baseline = summary.get("baseline")
    return {
        "calibrationStatus": (summary.get("calibration") or {}).get("calibration_status"),
        "reps": [{"repIndex": rep["rep_index"], "usable": rep["is_usable"], "exclusionReason": rep["exclusion_reason"],
                  "durationMs": rep["rep_duration_ms"], "kneeRomDeg": rep["knee_rom_deg"],
                  "trunkLeanDeg": rep["trunk_lean_max_deg"],
                  "kneeRomRatio": rep["knee_rom_ratio_to_baseline"],
                  "durationRatio": rep["rep_duration_ratio_to_baseline"],
                  "trunkLeanDeltaDeg": rep["trunk_lean_delta_deg"]}
                 for rep in summary.get("reps") or []],
        "baseline": {"method": baseline["baseline_method"], "repsUsed": baseline["n_reps_used"],
                     "kneeRomDeg": baseline["knee_rom_ref_deg"], "durationMs": baseline["rep_duration_ref_ms"],
                     "trunkLeanDeg": baseline["trunk_lean_ref_deg"]} if baseline else None,
    }


def plan_item_view(item):
    # "order" is its place in the plan (0 first); "position" is where the patient is (seated, standing...).
    return {"id": item.id, "exerciseId": item.exercise_id, **prescription_view(item), "minutes": item.minutes,
            "order": item.position, "startDate": item.start_date.isoformat(),
            "endDate": item.end_date.isoformat() if item.end_date else None}


@router.get("/patients")
def list_patients(clinician=Depends(require_clinician), db=Depends(get_db)):
    now = patient_api.utcnow()
    visible = visible_patients(db, clinician)
    rows = db.execute(select(User, Patient).join(Patient, Patient.user_id == User.id)
                      .where(User.id.in_(visible))).all() if visible else []
    mains = dict(db.execute(select(CareTeamMember.patient_id, CareTeamMember.clinician_id)
                            .where(CareTeamMember.patient_id.in_(visible), CareTeamMember.is_main)).all()) if visible else {}
    patients = []
    for user, patient in rows:
        today = now.astimezone(ZoneInfo(patient.timezone)).date()
        since = shared_since(patient)
        progress = progress_view(db, user, patient, ATTENTION_WINDOW_DAYS, now, since)
        current = active_items(db, user.id, today)
        has_plan = bool(current)
        locked = locked_count(db, user.id, current)
        last_unwell = db.scalar(select(UnwellReport.reported_at).where(*shared_reports(user.id, since))
                                .order_by(UnwellReport.reported_at.desc()).limit(1))
        unacknowledged = unacknowledged_count(db, user.id, since)
        totals = progress["totals"]
        before = week_before(db, user, patient, now)
        patients.append({
            "id": str(user.id), "firstName": user.first_name, "timezone": patient.timezone,
            "birthYear": patient.birth_year, "age": age(patient, now),
            # Paused or discharged: no attention reasons (nothing is expected of them), but an unwell report
            # still counts, since they can still report one.
            "reasons": safety_reasons(db, user.id, attention(progress, has_plan, unacknowledged, locked, is_new(user, now))
                                      if patient.status == "active" else (["unwell"] if unacknowledged else []), since),
            "status": patient.status,
            "unacknowledgedUnwell": unacknowledged,
            "exercisesNeedingBaseline": locked,
            "lastActivityAt": progress["lastActivityAt"], "lastUnwellAt": as_utc(last_unwell),
            "last7Days": {"planned": totals["planned"], "done": totals["done"], "adherence": totals["adherence"],
                          "activeDays": totals["activeDays"], "unwellReports": totals["unwellReports"]},
            "previous7Days": before,
            "trend": trend(totals["adherence"], before["adherence"]),
            "joinedAt": as_utc(user.created_at),
            # full / view on their care team, or head (sees them as head of the clinic, not on the team).
            "myAccess": visible[user.id],
            "mainClinicianId": str(mains[user.id]) if user.id in mains else None,
        })

    def order(entry):
        rank = min((REASONS.index(r) for r in entry["reasons"]), default=len(REASONS))
        if entry["status"] != "active" and not entry["reasons"]:
            rank = len(REASONS) + 1  # after everyone active
        # Within a reason: most recent unwell first, then longest without activity (never = first).
        unwell = -(entry["lastUnwellAt"].timestamp()) if entry["lastUnwellAt"] else 0
        active = entry["lastActivityAt"].timestamp() if entry["lastActivityAt"] else float("-inf")
        return (rank, unwell, active, entry["firstName"].lower())

    patients.sort(key=order)
    record(db, clinician, "patients.listed", commit=True, count=len(patients))
    return {"asOf": now, "windowDays": ATTENTION_WINDOW_DAYS, "patients": patients}


@router.get("/patients/{patient_id}")
def get_patient_detail(patient_id: uuid.UUID, days: int = Query(28, ge=1, le=365),
                       clinician=Depends(require_clinician), db=Depends(get_db)):
    user, patient = patient_for(db, clinician, patient_id, "view")
    now = patient_api.utcnow()
    today = now.astimezone(ZoneInfo(patient.timezone)).date()
    current = active_items(db, user.id, today)
    upcoming = list(db.scalars(select(PlanItem).where(PlanItem.patient_id == user.id, PlanItem.start_date > today)
                              .order_by(PlanItem.start_date, PlanItem.position, PlanItem.id)))
    since = shared_since(patient)
    results = list(db.scalars(select(ExerciseResult).where(
        ExerciseResult.patient_id == user.id, *([ExerciseResult.created_at >= since] if since is not None else []))
        .order_by(ExerciseResult.created_at.desc(), ExerciseResult.id.desc()).limit(20)))
    linked = {r.session_id for r in results if r.session_id}
    summaries = dict(db.execute(select(Session.session_id, Session.summary)
                                .where(Session.session_id.in_(linked))).all()) if linked else {}
    reports = db.scalars(select(UnwellReport).where(*shared_reports(user.id, since))
                         .order_by(UnwellReport.reported_at.desc(), UnwellReport.id.desc()).limit(20))
    progress = progress_view(db, user, patient, days, now, since)
    week = progress_view(db, user, patient, ATTENTION_WINDOW_DAYS, now, since)
    report_rows = list(reports)
    acknowledgers = {u.id: u for u in db.scalars(select(User).where(
        User.id.in_({r.acknowledged_by for r in report_rows if r.acknowledged_by})))}
    unacknowledged = unacknowledged_count(db, user.id, since)
    alerts = alerts_by_report(db, [r.id for r in report_rows])
    record(db, clinician, "patient.viewed", user.id, commit=True, days=days)
    return {
        "asOf": now,  # when this was read: the page can say how fresh it is
        "patient": {"id": str(user.id), "firstName": user.first_name, "timezone": patient.timezone,
                    "birthYear": patient.birth_year, "age": age(patient, now),
                    "joinedAt": as_utc(user.created_at), "status": patient.status,
                    "statusChangedAt": as_utc(patient.status_changed_at), "statusReason": patient.status_reason},
        "reasons": safety_reasons(db, user.id, attention(week, bool(current), unacknowledged, locked_count(db, user.id, current), is_new(user, now))
                                  if patient.status == "active" else (["unwell"] if unacknowledged else []), since),
        "unacknowledgedUnwell": unacknowledged,
        "emergencyContact": contact_view(patient),
        "plan": {"today": today.isoformat(), "current": [plan_item_view(i) for i in current],
                 "upcoming": [plan_item_view(i) for i in upcoming]},
        "progress": progress,
        "recentResults": [{**result_view(r), "planItemId": r.plan_item_id,
                           "measured": measured_view(summaries.get(r.session_id))} for r in results],
        "unwellReports": [report_view(r, acknowledgers.get(r.acknowledged_by), alerts.get(r.id, ()))
                          for r in report_rows],
        "notes": recent_notes(db, user.id, 20),
        "planHistory": recent_changes(db, user.id, 10),
        "baselines": baselines_overview(db, user.id, list(dict.fromkeys(
            i.exercise_id for i in [*current, *upcoming]))),
        # What the viewer may do (access.py): full, view (read and add notes), or head (not on the care team).
        "myAccess": access_for(db, clinician, user.id),
        # Who gets their unwell emails, and the only one who can hand them over (lifecycle.py transfer).
        "mainClinician": person(db.get(User, main) if (main := main_clinician_id(db, user.id)) else None),
    }


class LoadIn(CamelModel):
    """Something to hold or wear, in the clinician's words ("Red band", "500 ml water bottle"). kg is
    optional, for charts of load over time."""

    description: str = Field(min_length=1, max_length=60)
    kg: float | None = Field(None, gt=0, le=50)

    @field_validator("description")
    @classmethod
    def _strip(cls, value):
        value = " ".join(value.split())
        if not value:
            raise ValueError("load description is empty")
        return value


class PlanItemIn(CamelModel):
    exercise_id: str = Field(pattern=EXERCISE_ID)
    target: Target  # per set, and per side for exercises done on each side
    minutes: int = Field(ge=1, le=60)
    sets: int = Field(1, ge=1, le=MAX_SETS)
    side: Literal["left", "right"] | None = None  # None: both sides (or not applicable)
    position: Literal["seated", "standing_with_support", "standing"] | None = None
    load: LoadIn | None = None
    rest_seconds: int | None = Field(None, ge=0, le=MAX_REST_SECONDS)
    days_of_week: list[Literal[DAYS]] | None = Field(None, min_length=1, max_length=7)  # None: every day

    @model_validator(mode="after")
    def _fits_the_exercise(self):
        if (self.target.reps is None) == (self.target.seconds is None):
            raise ValueError("target needs exactly one of reps or seconds")
        # Only exercises in the registry (exercises/*.json), prescribed the way it allows.
        exercise = EXERCISES.get(self.exercise_id)
        if exercise is None:
            raise ValueError(f"unknown exercise {self.exercise_id!r}")
        key = target_key(self.exercise_id)
        if getattr(self.target, key, None) is None:
            raise ValueError(f"{self.exercise_id} is measured in {key}")
        if self.side is not None and exercise["sides"] != "each":
            raise ValueError(f"{self.exercise_id} isn't done on one side at a time, so it has no side")
        if self.position is not None and self.position not in exercise["positions"]:
            allowed = ", ".join(exercise["positions"]) or "none (it has its own)"
            raise ValueError(f"{self.exercise_id} positions: {allowed}")
        if self.load is not None and not exercise["loads"]:
            raise ValueError(f"{self.exercise_id} doesn't take a load")
        if self.rest_seconds is not None and self.sets == 1:
            self.rest_seconds = None  # nothing to rest between
        if self.days_of_week is not None:
            if len(set(self.days_of_week)) != len(self.days_of_week):
                raise ValueError("each day once")
            # Mon..Sun order; all seven is the same as every day.
            self.days_of_week = None if len(self.days_of_week) == 7 else sorted(self.days_of_week, key=DAYS.index)
        return self

    def prescription(self):
        """The plan_items columns for this item, besides exercise_id and dates."""
        return {"target_reps": self.target.reps, "target_seconds": self.target.seconds, "minutes": self.minutes,
                "sets": self.sets, "side": self.side, "body_position": self.position,
                "load": self.load.model_dump(exclude_none=True) if self.load else None,
                "rest_seconds": self.rest_seconds, "days_of_week": self.days_of_week}


class PlanIn(CamelModel):
    items: list[PlanItemIn] = Field(max_length=12)  # empty = no exercises from that date
    start_date: date | None = None  # default: the patient's today


def same(item, new):
    return item.exercise_id == new.exercise_id and all(
        getattr(item, column) == value for column, value in new.prescription().items())


@router.put("/patients/{patient_id}/plan")
def set_plan(patient_id: uuid.UUID, body: PlanIn, clinician=Depends(require_clinician), db=Depends(get_db)):
    """Replace the plan from start_date on, without rewriting the past.

    Items that stay the same are kept, so today's results still count against them. Starting today,
    an exercise that stays in the plan also keeps its item when only its prescription changes (results
    store the prescription they were done against, so nothing is lost). Starting later, today's
    plan is left exactly as it is. Dropped items end the day before start_date, or are removed if
    they hadn't started yet.
    """
    user, patient = patient_for(db, clinician, patient_id, "edit")
    today = patient_api.utcnow().astimezone(ZoneInfo(patient.timezone)).date()
    start = body.start_date or today
    if start < today:
        raise ApiError(HTTPStatus.BAD_REQUEST, "A plan can start today or later, not in the past.", "past_start")
    if start > today + timedelta(days=365):
        raise ApiError(HTTPStatus.BAD_REQUEST, "A plan can start at most a year ahead.", "far_start")

    existing = active_items(db, user.id, start)
    later = list(db.scalars(select(PlanItem).where(PlanItem.patient_id == user.id, PlanItem.start_date > start)))
    unmatched = list(existing)
    matches = {}
    for index, new in enumerate(body.items):  # identical items first, so they keep their own row
        match = next((item for item in unmatched if same(item, new)), None)
        if match is not None:
            unmatched.remove(match)
            matches[index] = match
    if start == today:
        for index, new in enumerate(body.items):
            if index not in matches:
                match = next((item for item in unmatched if item.exercise_id == new.exercise_id), None)
                if match is not None:
                    unmatched.remove(match)
                    for column, value in new.prescription().items():
                        setattr(match, column, value)
                    matches[index] = match
    for position, new in enumerate(body.items):
        match = matches.get(position)
        if match is not None:
            match.position = position
            match.end_date = None
        else:
            db.add(PlanItem(patient_id=user.id, exercise_id=new.exercise_id, position=position, start_date=start,
                            **new.prescription()))
    for item in unmatched + later:
        if item.start_date < start:
            item.end_date = start - timedelta(days=1)
        else:
            db.delete(item)  # never started: nothing to keep (results, if any, keep their data)
    # The history entry goes in the same commit as the change, so the two can't disagree.
    db.add(PlanChange(patient_id=user.id, author_id=clinician.id, start_date=start, created_at=patient_api.utcnow(),
                      items=[item.model_dump(by_alias=True, exclude_none=True) for item in body.items]))
    record(db, clinician, "plan.changed", user.id, startDate=start.isoformat(), exercises=len(body.items))
    db.commit()
    return {"startDate": start.isoformat(),
            "items": [plan_item_view(i) for i in active_items(db, user.id, start)]}


@router.post("/patients/{patient_id}/unwell-reports/{report_id}/acknowledge")
def acknowledge_unwell(patient_id: uuid.UUID, report_id: int, clinician=Depends(require_clinician),
                       db=Depends(get_db)):
    """Mark one unwell report as seen. Doing it again changes nothing (the first acknowledgement stands)."""
    user, _ = patient_for(db, clinician, patient_id, "edit")
    report = db.get(UnwellReport, report_id)
    if report is None or report.patient_id != user.id:
        raise ApiError(HTTPStatus.NOT_FOUND, "No such report.", "not_found")
    if report.acknowledged_at is None:
        report.acknowledged_at = patient_api.utcnow()
        report.acknowledged_by = clinician.id
        record(db, clinician, "unwell.acknowledged", user.id, reportId=report.id)
        db.commit()
    acknowledger = db.get(User, report.acknowledged_by) if report.acknowledged_by else None
    return {"report": report_view(report, acknowledger, alerts_by_report(db, [report.id]).get(report.id, ())), "unacknowledgedUnwell": unacknowledged_count(db, user.id)}


class NoteIn(CamelModel):
    body: str = Field(min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def _not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("body is empty")
        return value


@router.get("/patients/{patient_id}/notes")
def list_notes(patient_id: uuid.UUID, clinician=Depends(require_clinician), db=Depends(get_db)):
    user, _ = patient_for(db, clinician, patient_id, "view")
    record(db, clinician, "notes.viewed", user.id, commit=True)
    return recent_notes(db, user.id, 500)


@router.post("/patients/{patient_id}/notes", status_code=HTTPStatus.CREATED)
def add_note(patient_id: uuid.UUID, body: NoteIn, clinician=Depends(require_clinician), db=Depends(get_db)):
    user, _ = patient_for(db, clinician, patient_id, "note")
    note = ClinicianNote(patient_id=user.id, author_id=clinician.id, body=body.body, created_at=patient_api.utcnow())
    db.add(note)
    db.flush()
    record(db, clinician, "note.added", user.id, noteId=note.id)
    db.commit()
    return note_view(note, clinician)


@router.get("/patients/{patient_id}/plan/history")
def plan_history(patient_id: uuid.UUID, clinician=Depends(require_clinician), db=Depends(get_db)):
    user, _ = patient_for(db, clinician, patient_id, "view")
    record(db, clinician, "plan_history.viewed", user.id, commit=True)
    return recent_changes(db, user.id, 500)
