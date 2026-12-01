"""Clinician endpoints for baselines (rules in baselines.py). Only for the clinician's own patients.

  GET  /api/patients/{id}/baselines    each exercise in the plan (today's and upcoming), then any others
                                       with a baseline: approved or needed, and how it was introduced
  POST /api/patients/{id}/baselines    approve a baseline, replacing the current one for that exercise:
                                         camera exercise: {exerciseId, sessionId, note?}, a session from
                                           POST /api/patients/{id}/baseline-sessions with enough usable reps
                                         other exercise:  {exerciseId, note?}, done together in clinic
  GET  /api/patients/{id}/baselines/history
                                       every baseline, replaced ones too, newest first

Recording again needs no endpoint: upload another baseline session, and approve the one to keep.
"""

from http import HTTPStatus
import uuid
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import select

from .core import clock
from .core.schemas import CamelModel
from .baselines import (BASELINE_REPS, CAMERA_EXERCISES, baseline_view, baselines_overview, current_baselines,
                        approvable_reps)
from .audit import record
from .access import patient_for
from .deps import ApiError, get_db, require_clinician
from .models import Baseline, PlanItem, Session, User
from .patient_api import EXERCISE_ID, active_items

router = APIRouter(prefix="/api")


class BaselineIn(CamelModel):
    exercise_id: str = Field(pattern=EXERCISE_ID)
    session_id: str | None = Field(None, max_length=64)
    note: str | None = Field(None, max_length=1000)


def plan_exercises(db, patient_id, today):
    """Exercise ids in today's and upcoming plan items, in plan order, each once."""
    current = active_items(db, patient_id, today)
    upcoming = db.scalars(select(PlanItem).where(PlanItem.patient_id == patient_id, PlanItem.start_date > today)
                          .order_by(PlanItem.start_date, PlanItem.position, PlanItem.id))
    return list(dict.fromkeys(item.exercise_id for item in [*current, *upcoming]))


@router.get("/patients/{patient_id}/baselines")
def list_baselines(patient_id: uuid.UUID, clinician=Depends(require_clinician), db=Depends(get_db)):
    user, patient = patient_for(db, clinician, patient_id, "view")
    today = clock.utcnow().astimezone(ZoneInfo(patient.timezone)).date()
    record(db, clinician, "baselines.viewed", user.id, commit=True)
    return {"neededReps": BASELINE_REPS, "cameraExercises": sorted(CAMERA_EXERCISES),
            "exercises": baselines_overview(db, user.id, plan_exercises(db, user.id, today))}


@router.get("/patients/{patient_id}/baselines/history")
def baseline_history(patient_id: uuid.UUID, clinician=Depends(require_clinician), db=Depends(get_db)):
    user, _ = patient_for(db, clinician, patient_id, "view")
    record(db, clinician, "baselines.viewed", user.id, commit=True, history=True)
    rows = list(db.scalars(select(Baseline).where(Baseline.patient_id == user.id)
                           .order_by(Baseline.approved_at.desc(), Baseline.id.desc())))
    approvers = {u.id: u for u in db.scalars(select(User).where(
        User.id.in_({row.approved_by for row in rows if row.approved_by})))}
    return [baseline_view(row, approvers.get(row.approved_by)) for row in rows]


@router.post("/patients/{patient_id}/baselines", status_code=HTTPStatus.CREATED)
def approve_baseline(patient_id: uuid.UUID, body: BaselineIn, clinician=Depends(require_clinician),
                     db=Depends(get_db)):
    user, _ = patient_for(db, clinician, patient_id, "edit")
    camera = body.exercise_id in CAMERA_EXERCISES
    count = None
    if camera:
        if body.session_id is None:
            raise ApiError(HTTPStatus.BAD_REQUEST, "Record this exercise with the camera first.", "needs_recording")
        session = db.scalar(select(Session).where(Session.session_id == body.session_id))
        if (session is None or session.participant_id != user.participant_id or session.purpose != "baseline"
                or session.exercise_id != body.exercise_id):
            raise ApiError(HTTPStatus.BAD_REQUEST, "That recording wasn't found for this patient and exercise.",
                           "unknown_session")
        count = approvable_reps(session.summary)
        if count < BASELINE_REPS:
            raise ApiError(HTTPStatus.BAD_REQUEST,
                           f"The camera saw {count} clear reps; {BASELINE_REPS} are needed. Try again.",
                           "not_enough_reps")
    elif body.session_id is not None:
        raise ApiError(HTTPStatus.BAD_REQUEST, "The camera can't record this exercise yet.", "no_camera_counter")

    now = clock.utcnow()
    for old in current_baselines(db, user.id).values():
        if old.exercise_id == body.exercise_id:
            old.replaced_at = now
    baseline = Baseline(patient_id=user.id, exercise_id=body.exercise_id,
                        method="camera" if camera else "in_person", session_id=body.session_id if camera else None,
                        usable_reps=count, note=(body.note or "").strip() or None,
                        approved_by=clinician.id, approved_at=now)
    db.add(baseline)
    record(db, clinician, "baseline.approved", user.id, exerciseId=body.exercise_id, method=baseline.method,
           sessionId=baseline.session_id)
    db.commit()
    return baseline_view(baseline, clinician)
