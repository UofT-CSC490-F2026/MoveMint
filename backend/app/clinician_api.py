"""Clinician endpoints (build step 6). A clinician sees only their own patients: patients.clinician_id,
set when the patient redeemed that clinician's referral code. Anyone else's patient is a 404, so the
API doesn't reveal who exists.

  GET /api/patients                    own patients, the ones needing attention first, with the reasons,
                                       and adherence this week vs last (trend: up / down / steady)
  GET /api/patients/{id}?days=28       one patient: plan, progress, recent results and unwell reports
  PUT /api/patients/{id}/plan          a new plan from a date (today or later) onward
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
import uuid
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import Field, field_validator, model_validator
from sqlalchemy import func, select

from .audit import record
from .baselines import baselines_overview, current_baselines
from .deps import ApiError, get_db, require_clinician
from .exercises import EXERCISES, target_key
from .models import (Alert, ClinicianNote, ExerciseResult, Patient, PlanChange, PlanItem, Session, UnwellReport,
                     User)
from .notify import alert_view
from . import patient_api
from .patient_api import (EXERCISE_ID, CamelModel, Target, active_items, as_utc, contact_view, progress_view,
                          result_view, target_view)

router = APIRouter(prefix="/api")

# Who needs attention, most urgent first, so the dashboard can say exactly why someone is near the top.
# "unwell" = any unwell report their clinician hasn't acknowledged yet, however old; "needs_baseline" =
# an exercise in today's plan hasn't been introduced in clinic yet (so it's locked at home); the others
# are rules over the last 7 days.
ATTENTION_WINDOW_DAYS = 7
LOW_ADHERENCE = 0.5
REASONS = ("unwell", "needs_baseline", "no_activity", "low_adherence", "no_plan")
# Week-over-week: adherence this week vs the week before, "up"/"down" when it moved by at least this much.
TREND_STEP = 0.1


def week_before(db, user, patient, now):
    """{planned, done, adherence} for the 7 days before the last 7."""
    days = progress_view(db, user, patient, 2 * ATTENTION_WINDOW_DAYS, now)["days"][:ATTENTION_WINDOW_DAYS]
    planned = sum(day["planned"] for day in days)
    done = sum(day["done"] for day in days)
    return {"planned": planned, "done": done, "adherence": round(done / planned, 3) if planned else None}


def trend(this_week, last_week):
    """"up", "down", "steady", or None when either week had nothing planned (no fair comparison)."""
    if this_week is None or last_week is None:
        return None
    change = this_week - last_week
    return "up" if change >= TREND_STEP else "down" if change <= -TREND_STEP else "steady"


def own_patient(db, clinician, patient_id):
    """(user, patients row) for one of this clinician's patients, else 404."""
    row = db.get(Patient, patient_id)
    user = db.get(User, patient_id) if row else None
    if row is None or user is None or row.clinician_id != clinician.id:
        raise ApiError(HTTPStatus.NOT_FOUND, "No such patient.", "not_found")
    return user, row


def attention(progress, has_plan, unacknowledged, locked=0):
    """Reasons (most urgent first) from a 7-day progress view, the count of unacknowledged reports and
    the number of today's exercises still waiting for a baseline."""
    totals = progress["totals"]
    reasons = []
    if unacknowledged:
        reasons.append("unwell")
    if locked:
        reasons.append("needs_baseline")
    if has_plan and totals["planned"] and totals["activeDays"] == 0:  # locked-only plans can't be done yet
        reasons.append("no_activity")
    elif totals["adherence"] is not None and totals["adherence"] < LOW_ADHERENCE:
        reasons.append("low_adherence")
    if not has_plan:
        reasons.append("no_plan")
    return reasons


def unacknowledged_count(db, patient_id):
    return db.scalar(select(func.count()).select_from(UnwellReport)
                     .where(UnwellReport.patient_id == patient_id, UnwellReport.acknowledged_at.is_(None)))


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


def change_view(change, author):
    return {"id": change.id, "startDate": change.start_date.isoformat(), "items": change.items,
            "createdAt": as_utc(change.created_at), "author": person(author)}


def recent_notes(db, patient_id, limit):
    rows = list(db.scalars(select(ClinicianNote).where(ClinicianNote.patient_id == patient_id)
                           .order_by(ClinicianNote.created_at.desc(), ClinicianNote.id.desc()).limit(limit)))
    names = authors(db, rows)
    return [note_view(row, names.get(row.author_id)) for row in rows]


def recent_changes(db, patient_id, limit):
    rows = list(db.scalars(select(PlanChange).where(PlanChange.patient_id == patient_id)
                           .order_by(PlanChange.created_at.desc(), PlanChange.id.desc()).limit(limit)))
    names = authors(db, rows)
    return [change_view(row, names.get(row.author_id)) for row in rows]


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
    return {"id": item.id, "exerciseId": item.exercise_id, "target": target_view(item), "minutes": item.minutes,
            "position": item.position, "startDate": item.start_date.isoformat(),
            "endDate": item.end_date.isoformat() if item.end_date else None}


@router.get("/patients")
def list_patients(clinician=Depends(require_clinician), db=Depends(get_db)):
    now = patient_api.utcnow()
    rows = db.execute(select(User, Patient).join(Patient, Patient.user_id == User.id)
                      .where(Patient.clinician_id == clinician.id)).all()
    patients = []
    for user, patient in rows:
        today = now.astimezone(ZoneInfo(patient.timezone)).date()
        progress = progress_view(db, user, patient, ATTENTION_WINDOW_DAYS, now)
        current = active_items(db, user.id, today)
        has_plan = bool(current)
        locked = locked_count(db, user.id, current)
        last_unwell = db.scalar(select(UnwellReport.reported_at).where(UnwellReport.patient_id == user.id)
                                .order_by(UnwellReport.reported_at.desc()).limit(1))
        unacknowledged = unacknowledged_count(db, user.id)
        totals = progress["totals"]
        before = week_before(db, user, patient, now)
        patients.append({
            "id": str(user.id), "firstName": user.first_name, "timezone": patient.timezone,
            # Paused or discharged: no attention reasons (nothing is expected of them), but an unwell report
            # still counts, since they can still report one.
            "reasons": attention(progress, has_plan, unacknowledged, locked) if patient.status == "active"
            else (["unwell"] if unacknowledged else []),
            "status": patient.status,
            "unacknowledgedUnwell": unacknowledged,
            "exercisesNeedingBaseline": locked,
            "lastActivityAt": progress["lastActivityAt"], "lastUnwellAt": as_utc(last_unwell),
            "last7Days": {"planned": totals["planned"], "done": totals["done"], "adherence": totals["adherence"],
                          "activeDays": totals["activeDays"], "unwellReports": totals["unwellReports"]},
            "previous7Days": before,
            "trend": trend(totals["adherence"], before["adherence"]),
            "joinedAt": as_utc(user.created_at),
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
    user, patient = own_patient(db, clinician, patient_id)
    now = patient_api.utcnow()
    today = now.astimezone(ZoneInfo(patient.timezone)).date()
    current = active_items(db, user.id, today)
    upcoming = list(db.scalars(select(PlanItem).where(PlanItem.patient_id == user.id, PlanItem.start_date > today)
                              .order_by(PlanItem.start_date, PlanItem.position, PlanItem.id)))
    results = list(db.scalars(select(ExerciseResult).where(ExerciseResult.patient_id == user.id)
                              .order_by(ExerciseResult.created_at.desc(), ExerciseResult.id.desc()).limit(20)))
    linked = {r.session_id for r in results if r.session_id}
    summaries = dict(db.execute(select(Session.session_id, Session.summary)
                                .where(Session.session_id.in_(linked))).all()) if linked else {}
    reports = db.scalars(select(UnwellReport).where(UnwellReport.patient_id == user.id)
                         .order_by(UnwellReport.reported_at.desc(), UnwellReport.id.desc()).limit(20))
    progress = progress_view(db, user, patient, days, now)
    week = progress_view(db, user, patient, ATTENTION_WINDOW_DAYS, now)
    report_rows = list(reports)
    acknowledgers = {u.id: u for u in db.scalars(select(User).where(
        User.id.in_({r.acknowledged_by for r in report_rows if r.acknowledged_by})))}
    unacknowledged = unacknowledged_count(db, user.id)
    alerts = alerts_by_report(db, [r.id for r in report_rows])
    record(db, clinician, "patient.viewed", user.id, commit=True, days=days)
    return {
        "asOf": now,  # when this was read: the page can say how fresh it is
        "patient": {"id": str(user.id), "firstName": user.first_name, "timezone": patient.timezone,
                    "joinedAt": as_utc(user.created_at), "status": patient.status,
                    "statusChangedAt": as_utc(patient.status_changed_at), "statusReason": patient.status_reason},
        "reasons": attention(week, bool(current), unacknowledged, locked_count(db, user.id, current))
        if patient.status == "active" else (["unwell"] if unacknowledged else []),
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
    }


class PlanItemIn(CamelModel):
    exercise_id: str = Field(pattern=EXERCISE_ID)
    target: Target
    minutes: int = Field(ge=1, le=60)

    @model_validator(mode="after")
    def _one_target(self):
        if (self.target.reps is None) == (self.target.seconds is None):
            raise ValueError("target needs exactly one of reps or seconds")
        # Only exercises in the registry (exercises/*.json), measured the way it says (reps or seconds).
        if self.exercise_id not in EXERCISES:
            raise ValueError(f"unknown exercise {self.exercise_id!r}")
        key = target_key(self.exercise_id)
        if getattr(self.target, key, None) is None:
            raise ValueError(f"{self.exercise_id} is measured in {key}")
        return self


class PlanIn(CamelModel):
    items: list[PlanItemIn] = Field(max_length=12)  # empty = no exercises from that date
    start_date: date | None = None  # default: the patient's today


def same(item, new):
    return (item.exercise_id == new.exercise_id and item.target_reps == new.target.reps
            and item.target_seconds == new.target.seconds and item.minutes == new.minutes)


@router.put("/patients/{patient_id}/plan")
def set_plan(patient_id: uuid.UUID, body: PlanIn, clinician=Depends(require_clinician), db=Depends(get_db)):
    """Replace the plan from start_date on, without rewriting the past.

    Items that stay the same are kept, so today's results still count against them. Starting today,
    an exercise that stays in the plan also keeps its item when only its target or minutes change
    (results store the target they were done against, so nothing is lost). Starting later, today's
    plan is left exactly as it is. Dropped items end the day before start_date, or are removed if
    they hadn't started yet.
    """
    user, patient = own_patient(db, clinician, patient_id)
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
                    match.target_reps, match.target_seconds = new.target.reps, new.target.seconds
                    match.minutes = new.minutes
                    matches[index] = match
    for position, new in enumerate(body.items):
        match = matches.get(position)
        if match is not None:
            match.position = position
            match.end_date = None
        else:
            db.add(PlanItem(patient_id=user.id, exercise_id=new.exercise_id, position=position,
                            target_reps=new.target.reps, target_seconds=new.target.seconds,
                            minutes=new.minutes, start_date=start))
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
    user, _ = own_patient(db, clinician, patient_id)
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
    user, _ = own_patient(db, clinician, patient_id)
    record(db, clinician, "notes.viewed", user.id, commit=True)
    return recent_notes(db, user.id, 500)


@router.post("/patients/{patient_id}/notes", status_code=HTTPStatus.CREATED)
def add_note(patient_id: uuid.UUID, body: NoteIn, clinician=Depends(require_clinician), db=Depends(get_db)):
    user, _ = own_patient(db, clinician, patient_id)
    note = ClinicianNote(patient_id=user.id, author_id=clinician.id, body=body.body, created_at=patient_api.utcnow())
    db.add(note)
    db.flush()
    record(db, clinician, "note.added", user.id, noteId=note.id)
    db.commit()
    return note_view(note, clinician)


@router.get("/patients/{patient_id}/plan/history")
def plan_history(patient_id: uuid.UUID, clinician=Depends(require_clinician), db=Depends(get_db)):
    user, _ = own_patient(db, clinician, patient_id)
    record(db, clinician, "plan_history.viewed", user.id, commit=True)
    return recent_changes(db, user.id, 500)
