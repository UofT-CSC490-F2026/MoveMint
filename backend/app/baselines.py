"""Baselines: the rules, shared by the patient, clinician and session endpoints.

Exercises normally require introduction in clinic and an approved baseline (models.Baseline).
Sit-to-stand in heuristic feedback mode can instead use geometric checks without a movement baseline:
  - exercises with a camera counter: a session recorded on the clinician's computer, with at least
    BASELINE_REPS usable reps (as the pipeline judged them), that the clinician chose as the ideal;
  - the others: marked as done together in clinic (no recording until they get a camera counter).
"""

from datetime import date
from http import HTTPStatus

from sqlalchemy import select

from .deps import ApiError
from .coaching import baseline_optional
# Exercises the camera can count: camera is set in exercises/<id>.json (the frontend has a counter for
# each, and the pipeline processes it; tests/test_exercises.py checks both).
from .exercises import CAMERA_EXERCISES
from .models import Baseline, Session, User

BASELINE_REPS = 3


def current_baselines(db, patient_id):
    """{exercise_id: Baseline} for the patient's approved, not replaced, baselines."""
    rows = db.scalars(select(Baseline).where(Baseline.patient_id == patient_id, Baseline.replaced_at.is_(None))
                      .order_by(Baseline.approved_at, Baseline.id))
    return {row.exercise_id: row for row in rows}  # the newest wins, if two ever slipped in


def introduced_since(db, patient_id, tz):
    """{exercise_id: the patient's first calendar day it was introduced}. Exercises carried over from
    before baselines count as always introduced. Used so adherence only counts what could be done."""
    from .patient_api import as_utc  # here to avoid an import cycle

    days = {}
    for row in db.scalars(select(Baseline).where(Baseline.patient_id == patient_id)):
        day = date.min if row.method == "carried_over" else as_utc(row.approved_at).astimezone(tz).date()
        days[row.exercise_id] = min(day, days.get(row.exercise_id, date.max))
    return days


def require_baseline(db, patient_id, exercise_id):
    if baseline_optional(exercise_id):
        return
    if exercise_id not in current_baselines(db, patient_id):
        raise ApiError(HTTPStatus.FORBIDDEN, "Your care team will show you this exercise first.", "needs_baseline")


def pipeline_baseline_sessions(db, patient_id, participant_id, candidate=None):
    """(approved, excluded) session ids: the approved camera baselines, and every other clinic recording
    (attempts not approved, and replaced baselines). `candidate` is a clinic recording being uploaded
    right now: not approved yet, so excluded too.

    Session processing uses these to exclude rejected recordings and restrict reference selection
    to approved sessions. Carried-over introductions retain chronological home references.
    """
    approved = {b.session_id for b in current_baselines(db, patient_id).values() if b.method == "camera"}
    clinic = set(db.scalars(select(Session.session_id).where(Session.participant_id == participant_id,
                                                             Session.purpose == "baseline")))
    if candidate:
        clinic.add(candidate)
    return sorted(approved), sorted(clinic - approved)


def usable_reps(summary):
    """Usable reps in one processed session (POST /api/sessions response)."""
    return sum(1 for rep in summary.get("reps") or [] if rep.get("is_usable"))


def baseline_check(summary):
    count = usable_reps(summary)
    return {"usableReps": count, "needed": BASELINE_REPS, "ok": count >= BASELINE_REPS}


def baseline_view(baseline, approver=None):
    from .patient_api import as_utc  # here to avoid an import cycle

    return {"id": baseline.id, "exerciseId": baseline.exercise_id, "method": baseline.method,
            "sessionId": baseline.session_id, "usableReps": baseline.usable_reps, "note": baseline.note,
            "approvedAt": as_utc(baseline.approved_at),
            "approvedBy": {"id": str(approver.id), "firstName": approver.first_name} if approver else None,
            "replacedAt": as_utc(baseline.replaced_at)}


def baselines_overview(db, patient_id, exercise_ids):
    """One entry per exercise (the plan's, then any others with a baseline), for the clinician."""
    current = current_baselines(db, patient_id)
    ordered = list(dict.fromkeys([*exercise_ids, *sorted(current)]))
    approvers = {u.id: u for u in db.scalars(select(User).where(
        User.id.in_({b.approved_by for b in current.values() if b.approved_by})))}
    return [{"exerciseId": exercise_id, "camera": exercise_id in CAMERA_EXERCISES,
             "status": "approved" if exercise_id in current else "needed",
             "baseline": baseline_view(current[exercise_id], approvers.get(current[exercise_id].approved_by))
             if exercise_id in current else None}
            for exercise_id in ordered]
