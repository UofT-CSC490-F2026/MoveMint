"""Baselines: the rules, shared by the patient, clinician and session endpoints.

Every exercise requires introduction in clinic and an approved baseline (models.Baseline):
  - exercises with a camera counter: a session recorded on the clinician's computer, with at least
    BASELINE_REPS reps the classifier can use as references (form_analysis.references.reference_eligible),
    that the clinician chose as the ideal;
  - the others: marked as done together in clinic (no recording until they get a camera counter).
Free accounts have no clinician: their starter plan's exercises get a "self_guided" baseline instead
(self_guided.py), and their coaching is heuristic only (coaching_references).
"""

from datetime import date
from http import HTTPStatus

from sqlalchemy import select

from .core.clock import as_utc
from .deps import ApiError
# Exercises the camera can count: camera is set in exercises/<id>.json (the frontend has a counter for
# each, and the pipeline processes it; tests/test_exercises.py checks both).
from .exercises import CAMERA_EXERCISES
from .models import Baseline, Patient, Session, User

BASELINE_REPS = 3


def demo_self_baseline(request, exercise_id):
    """Explicit demo requests may practise camera exercises without clinic approval.

    This never creates an approved clinical baseline or changes patient access.
    """
    return (request.headers.get("x-demo-self-baseline") == "true"
            and exercise_id in CAMERA_EXERCISES)


def current_baselines(db, patient_id):
    """{exercise_id: Baseline} for the patient's approved, not replaced, baselines."""
    rows = db.scalars(select(Baseline).where(Baseline.patient_id == patient_id, Baseline.replaced_at.is_(None))
                      .order_by(Baseline.approved_at, Baseline.id))
    return {row.exercise_id: row for row in rows}  # the newest wins, if two ever slipped in


def introduced_since(db, patient_id, tz):
    """{exercise_id: the patient's first calendar day it was introduced}. Exercises carried over from
    before baselines count as always introduced. Used so adherence only counts what could be done."""
    days = {}
    for row in db.scalars(select(Baseline).where(Baseline.patient_id == patient_id)):
        day = date.min if row.method == "carried_over" else as_utc(row.approved_at).astimezone(tz).date()
        days[row.exercise_id] = min(day, days.get(row.exercise_id, date.max))
    return days


def require_baseline(db, patient_id, exercise_id):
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


def coaching_references(db, user):
    """The reference sessions coaching and session processing compare this patient with.

    Their approved camera baselines; None when they have none (chronological home references, as for
    exercises carried over from before baselines); [] for free accounts: heuristic only, as no clinician
    has seen how they move, so their own recordings are no ideal to compare with. An account that started
    free (self_check, as in clinician_api) and later joined a clinician stays heuristic only until that
    clinician approves a camera baseline: its home recordings were never checked by anyone.
    """
    patient = db.get(Patient, user.id)
    if patient is not None and patient.tier == "free":
        return []
    approved, _ = pipeline_baseline_sessions(db, user.id, user.participant_id)
    if patient is not None and patient.self_check is not None:
        return approved
    return approved or None


def baseline_check(summary):
    """Reps the classifier can use as references, so an approved baseline always enables it.

    Needs the processing response's "paths" (the unrounded feature rows), so it runs when the clinic
    recording is made and is stored on the session (summary["baselineCheck"]) for approval.
    """
    from .coaching import _package_paths
    from .reference_capture import reference_check

    _package_paths()
    count = reference_check(summary)["usableReps"]
    return {"usableReps": count, "needed": BASELINE_REPS, "ok": count >= BASELINE_REPS}


def store_baseline_check(db, session_id, check):
    session = db.scalar(select(Session).where(Session.session_id == session_id))
    session.summary = {**session.summary, "baselineCheck": check}
    db.commit()


def approvable_reps(summary):
    """The reference-ready rep count stored at recording time; recomputed for older recordings."""
    check = summary.get("baselineCheck")
    if isinstance(check, dict) and isinstance(check.get("usableReps"), int):
        return check["usableReps"]
    try:
        return baseline_check(summary)["usableReps"]
    except Exception:  # its feature files are gone: record again
        return 0


def baseline_view(baseline, approver=None):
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
