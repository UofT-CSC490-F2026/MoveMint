"""Where a patient is in the programme, who looks after them, and their own data.

Clinicians (full access to the patient; see access.py):
  POST /api/patients/{id}/pause       {reason?}  on hold: no exercises or reminders until resumed
  POST /api/patients/{id}/resume                 back to active
  POST /api/patients/{id}/discharge   {reason?}  finished the programme (can be resumed later)
  GET  /api/clinicians                           colleagues in the same clinic, to move a patient to
  POST /api/patients/{id}/transfer    {clinicianId}  main clinician only: hand the patient to a colleague
                                                 in the clinic; the old main clinician leaves the care team
Patients:
  GET    /api/me/export               everything MoveMint holds about them, as JSON
  DELETE /api/me   {confirm: "DELETE"}  delete their account and data (the audit log is kept)

Paused and discharged patients see no exercises (Today says why), can't save results, and get no
reminders. "I feel unwell" always works. The clinician list shows them last, without attention reasons.
"""

from http import HTTPStatus
from typing import Literal
import uuid

import logging

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import delete, or_, select, update

from .core import clock
from .core.clock import as_utc
from .core.schemas import CamelModel
from . import patient_api
from .audit import events_for, record
from .access import membership, patient_for, set_main_clinician
from .clinician_api import person
from .deps import ApiError, get_db, require_clinician
from .models import (Alert, Baseline, CareTeamMember, ClinicMember, ClinicianNote, ExerciseResult, Patient, PlanChange, PlanItem, ReferralCode,
                     Session, UnwellReport, User)
from .patient_api import contact_view, get_patient, result_view

router = APIRouter(prefix="/api")
LOGGER = logging.getLogger("movemint.lifecycle")


class ReasonIn(CamelModel):
    reason: str | None = Field(None, max_length=500)


class TransferIn(CamelModel):
    clinician_id: uuid.UUID


class DeleteIn(CamelModel):
    confirm: Literal["DELETE"]


def status_view(patient):
    return {"status": patient.status, "statusChangedAt": as_utc(patient.status_changed_at),
            "statusReason": patient.status_reason}


def _set_status(db, clinician, patient_id, status, action, reason=None):
    user, patient = patient_for(db, clinician, patient_id, "edit")
    patient.status = status
    patient.status_changed_at = clock.utcnow()
    patient.status_reason = (reason or "").strip() or None
    record(db, clinician, action, user.id, reason=patient.status_reason)
    db.commit()
    return status_view(patient)


@router.post("/patients/{patient_id}/pause")
def pause(patient_id: uuid.UUID, body: ReasonIn = ReasonIn(), clinician=Depends(require_clinician),
          db=Depends(get_db)):
    return _set_status(db, clinician, patient_id, "paused", "patient.paused", body.reason)


@router.post("/patients/{patient_id}/resume")
def resume(patient_id: uuid.UUID, clinician=Depends(require_clinician), db=Depends(get_db)):
    return _set_status(db, clinician, patient_id, "active", "patient.resumed")


@router.post("/patients/{patient_id}/discharge")
def discharge(patient_id: uuid.UUID, body: ReasonIn = ReasonIn(), clinician=Depends(require_clinician),
              db=Depends(get_db)):
    return _set_status(db, clinician, patient_id, "discharged", "patient.discharged", body.reason)


@router.get("/clinicians")
def list_clinicians(clinician=Depends(require_clinician), db=Depends(get_db)):
    """Everyone a patient could be moved to: active members of the asker's clinic, the asker excluded."""
    mine = membership(db, clinician)
    rows = db.scalars(select(User).join(ClinicMember, ClinicMember.user_id == User.id)
                      .where(ClinicMember.clinic_id == mine.clinic_id, ClinicMember.removed_at.is_(None),
                             User.id != clinician.id).order_by(User.first_name))
    return [person(row) for row in rows]


@router.post("/patients/{patient_id}/transfer")
def transfer(patient_id: uuid.UUID, body: TransferIn, clinician=Depends(require_clinician), db=Depends(get_db)):
    user, patient = patient_for(db, clinician, patient_id, "edit")
    main = db.get(CareTeamMember, (user.id, clinician.id))
    if not main.is_main:
        raise ApiError(HTTPStatus.FORBIDDEN, "Only the patient's main clinician can hand them over.", "not_main")
    target = db.get(User, body.clinician_id)
    target_membership = membership(db, target) if target is not None and target.role == "clinician" else None
    if target_membership is None or target_membership.clinic_id != membership(db, clinician).clinic_id:
        raise ApiError(HTTPStatus.BAD_REQUEST, "That clinician wasn't found.", "unknown_clinician")
    if target.id == clinician.id:
        raise ApiError(HTTPStatus.BAD_REQUEST, "This patient is already yours.", "same_clinician")
    set_main_clinician(db, patient, target.id, added_by=clinician.id)
    record(db, clinician, "patient.transferred", user.id, fromClinicianId=str(clinician.id),
           toClinicianId=str(target.id))
    db.commit()
    return {"patientId": str(user.id), "clinician": person(target)}


# ------------------------------------------------------------------------------------------- the patient's data

def _rows(db, model, *where, order=None):
    query = select(model).where(*where)
    if order is not None:
        query = query.order_by(order)
    return list(db.scalars(query))


@router.get("/me/export")
def export_my_data(context=Depends(get_patient), db=Depends(get_db)):
    """Everything about them in MoveMint, readable as it is. Camera recordings are summarized: the joint
    positions themselves are kept in the data store, and can be asked for from the care team."""
    user, patient = context
    clinician = db.get(User, patient.clinician_id) if patient.clinician_id else None
    reports = _rows(db, UnwellReport, UnwellReport.patient_id == user.id, order=UnwellReport.reported_at)
    alerts = _rows(db, Alert, Alert.patient_id == user.id, order=Alert.id)
    data = {
        "exportedAt": clock.utcnow(),
        "account": {"id": str(user.id), "firstName": user.first_name, "joinedAt": as_utc(user.created_at),
                    "timezone": patient.timezone, "birthYear": patient.birth_year, **status_view(patient),
                    "clinician": person(clinician) if clinician else None},
        "emergencyContact": contact_view(patient),
        "reminder": {"time": patient.reminder_time.strftime("%H:%M") if patient.reminder_time else None,
                     "channel": patient.reminder_channel, "destination": patient.reminder_destination},
        "plan": [{"exerciseId": i.exercise_id, **patient_api.prescription_view(i), "minutes": i.minutes,
                  "startDate": i.start_date.isoformat(), "endDate": i.end_date.isoformat() if i.end_date else None}
                 for i in _rows(db, PlanItem, PlanItem.patient_id == user.id, order=PlanItem.start_date)],
        "results": [result_view(r) for r in _rows(db, ExerciseResult, ExerciseResult.patient_id == user.id,
                                                 order=ExerciseResult.created_at)],
        "unwellReports": [{"reportedAt": as_utc(r.reported_at), "exerciseId": r.exercise_id, "details": r.details,
                           "acknowledgedAt": as_utc(r.acknowledged_at),
                           "alerts": [{"to": a.recipient, "channel": a.channel, "status": a.status,
                                       "text": a.body, "sentAt": as_utc(a.sent_at)}
                                      for a in alerts if a.unwell_report_id == r.id]} for r in reports],
        "baselines": [{"exerciseId": b.exercise_id, "method": b.method, "usableReps": b.usable_reps,
                       "approvedAt": as_utc(b.approved_at), "replacedAt": as_utc(b.replaced_at), "note": b.note}
                      for b in _rows(db, Baseline, Baseline.patient_id == user.id, order=Baseline.approved_at)],
        "cameraSessions": [{"sessionId": s.session_id, "exerciseId": s.exercise_id, "capturedAt": as_utc(s.captured_at),
                            "purpose": s.purpose, "reps": len((s.summary or {}).get("reps") or [])}
                           for s in _rows(db, Session, Session.participant_id == user.participant_id, order=Session.id)],
        "clinicianNotes": [{"body": n.body, "createdAt": as_utc(n.created_at)}
                           for n in _rows(db, ClinicianNote, ClinicianNote.patient_id == user.id,
                                          order=ClinicianNote.created_at)],
        "planChanges": [{"startDate": c.start_date.isoformat(), "items": c.items, "createdAt": as_utc(c.created_at)}
                        for c in _rows(db, PlanChange, PlanChange.patient_id == user.id, order=PlanChange.created_at)],
    }
    record(db, user, "data.exported", user.id, commit=True)
    data["accessHistory"] = events_for(db, user.id, 10000)
    return data


@router.delete("/me")
def delete_my_account(body: DeleteIn, request: Request, context=Depends(get_patient), db=Depends(get_db)):
    """Delete the patient and everything about them, in an order that works with or without database
    cascades. Kept: the audit log (who accessed what, and this deletion), as health-privacy law expects.

    Their stored recordings go first (<landing>/<participant_id>/, their silver and gold runs, debug
    summaries). If that fails nothing in the database is touched, so trying again finishes the job
    instead of leaving recordings no account points to. Not done here: the Cognito login (the app
    deletes it with the user's own token)."""
    user, _ = context
    try:
        delete_patient(db, user, request.app.state.get_processor(), actor=user)
    except StorageDeleteFailed:
        raise ApiError(HTTPStatus.SERVICE_UNAVAILABLE, "Your recordings couldn't be deleted just now, so your "
                       "account was kept. Please try again.", "storage_delete_failed")
    return {"deleted": True}


class StorageDeleteFailed(Exception):
    pass


def delete_patient(db, user, processor, actor):
    """Delete a patient and everything about them (committed); see DELETE /api/me. Also used by the admin
    command remove-user (users_admin.py), with actor None. Raises StorageDeleteFailed, touching nothing in
    the database, if their stored recordings couldn't be removed."""
    participant = user.participant_id
    session_ids = list(db.scalars(select(Session.session_id).where(Session.participant_id == participant)))
    try:
        processor.delete_participant(participant, session_ids)
    except Exception as exc:
        LOGGER.exception("Couldn't delete stored recordings for a closing account")
        raise StorageDeleteFailed() from exc
    record(db, actor, "account.deleted", user.id)
    reports = select(UnwellReport.id).where(UnwellReport.patient_id == user.id)
    db.execute(delete(Alert).where(or_(Alert.patient_id == user.id, Alert.unwell_report_id.in_(reports))))
    for model in (UnwellReport, ExerciseResult, Baseline, PlanItem, PlanChange, ClinicianNote):
        db.execute(delete(model).where(model.patient_id == user.id))
    db.execute(delete(Session).where(Session.participant_id == participant))
    db.execute(update(ReferralCode).where(ReferralCode.patient_id == user.id).values(patient_id=None))
    db.execute(delete(Patient).where(Patient.user_id == user.id))
    db.execute(delete(User).where(User.id == user.id))
    db.commit()
    return {"deleted": True}
