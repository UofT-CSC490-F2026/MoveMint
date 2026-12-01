"""The audit log: who viewed or changed whose data, and when (models.AuditEvent).

Endpoints record events with record(); the events are read with:
  GET /api/patients/{id}/audit   clinician: everything recorded about one of their patients
  GET /api/me/audit              patient: who looked at or changed their information

Recorded: clinicians opening a patient (detail, notes, plan history, baselines, the audit log itself),
listing patients or sessions, and every change (plan, note, acknowledgement, baseline, clinic recording,
referral codes, their alert email) and each reminder a clinician sends; patients changing their details, reporting feeling unwell, exporting or deleting their
data; admin commands. Not recorded: a patient reading their own Today or progress, which isn't access
by someone else.
"""

from http import HTTPStatus
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from .deps import get_db, require_clinician, require_patient
from .models import AuditEvent, User

router = APIRouter(prefix="/api")

# Plain-language names, for screens and exports. Keep in step with the record() calls.
ACTIONS = {
    "account.created": "Joined MoveMint",
    "account.deleted": "Deleted their account",
    "alert_email.changed": "Changed where unwell alerts are emailed",
    "audit.viewed": "Looked at the access history",
    "baseline.approved": "Approved a baseline",
    "baseline.recorded": "Recorded a baseline attempt",
    "baselines.viewed": "Looked at baselines",
    "birth_year.changed": "Changed the year of birth",
    "clinician.added": "Clinician account added",
    "clinician.invited": "Invited a clinician to the clinic",
    "clinician.invite_resent": "Sent a clinician invitation again",
    "clinician.invite_cancelled": "Cancelled a clinician invitation",
    "clinician.joined": "Joined the clinic",
    "clinician.role_changed": "Changed a clinician's role in the clinic",
    "clinician.removed": "Removed a clinician from the clinic",
    "clinic.created": "Set up a clinic",
    "care_team.added": "Added someone to the care team",
    "care_team.removed": "Took someone off the care team",
    "care_team.access_changed": "Changed someone's access on the care team",
    "care_team.main_changed": "Changed the main clinician",
    # No longer recorded (sign-in is an email code now), but kept so older events still read in plain words.
    "clinician.mfa_reset": "Clinician's sign-in app reset",
    "code.created": "Created a referral code",
    "code.expired": "Expired a referral code",
    "code.redeemed": "Joined a clinician with a referral code",
    "invite.sent": "Sent an email invitation",
    "invite.resent": "Sent an email invitation again",
    "invites.forgotten": "Forgot the email addresses of unused invitations",
    "contact.changed": "Changed the emergency contact",
    "contact.removed": "Removed the emergency contact",
    "data.exported": "Downloaded their data",
    "display.changed": "Changed text size or colours",
    "name.changed": "Changed the name",
    "note.added": "Added a note",
    "notes.viewed": "Read the notes",
    "patient.discharged": "Discharged the patient",
    "patient.paused": "Paused the programme",
    "patient.resumed": "Resumed the programme",
    "patient.transferred": "Moved the patient to another clinician",
    "patient.viewed": "Opened the patient's page",
    "patients.listed": "Looked at the patient list",
    "plan.changed": "Changed the plan",
    "plan.starter": "Got a starter plan from the sign-up self-check",
    "plan_history.viewed": "Looked at the plan history",
    "reminder.changed": "Changed the daily reminder",
    "reminder.sent": "Sent a reminder",
    "sessions.listed": "Looked at camera sessions",
    "timezone.changed": "Changed the time zone",
    "training_consent.changed": "Changed whether their recordings can improve MoveMint",
    "trends.viewed": "Looked at each exercise over time",
    "unwell.acknowledged": "Acknowledged an unwell report",
    "unwell.reported": "Reported feeling unwell",
    "fall.reported": "Reported a possible fall",
}


def record(db, actor, action, patient_id=None, commit=False, **detail):
    """Add one event (committed with the request's own commit, or now with commit=True).

    actor: the signed-in User, or None for admin/system. detail: ids and small facts only.
    """
    if action not in ACTIONS:
        raise ValueError(f"Unknown audit action {action!r}")
    from .patient_api import utcnow  # here to avoid an import cycle; the same clock as everything else

    db.add(AuditEvent(at=utcnow(), actor_id=actor.id if actor else None, actor_role=actor.role if actor else "system",
                      patient_id=patient_id, action=action, detail=detail or None))
    if commit:
        db.commit()


def event_view(event, actors):
    from .patient_api import as_utc

    actor = actors.get(event.actor_id)
    return {"id": event.id, "at": as_utc(event.at), "action": event.action, "what": ACTIONS.get(event.action, event.action),
            "actor": {"id": str(event.actor_id) if event.actor_id else None, "role": event.actor_role,
                      "firstName": actor.first_name if actor else None},
            "detail": event.detail}


def events_for(db, patient_id, limit, since=None):
    """The patient's events, newest first; only from `since` on when given (the care team's view after
    "Start fresh", patient_api.shared_since)."""
    rows = list(db.scalars(select(AuditEvent).where(AuditEvent.patient_id == patient_id,
                                                    *([AuditEvent.at >= since] if since is not None else []))
                           .order_by(AuditEvent.at.desc(), AuditEvent.id.desc()).limit(limit)))
    ids = {row.actor_id for row in rows if row.actor_id}
    actors = {u.id: u for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return [event_view(row, actors) for row in rows]


@router.get("/patients/{patient_id}/audit")
def patient_audit(patient_id: uuid.UUID, limit: int = Query(200, ge=1, le=1000),
                  clinician=Depends(require_clinician), db=Depends(get_db)):
    from .access import patient_for  # here to avoid an import cycle
    from .patient_api import shared_since

    user, patient = patient_for(db, clinician, patient_id, "view")
    record(db, clinician, "audit.viewed", user.id, commit=True)
    return events_for(db, user.id, limit, shared_since(patient))


@router.get("/me/audit")
def my_audit(limit: int = Query(200, ge=1, le=1000), user=Depends(require_patient), db=Depends(get_db)):
    """Everything recorded about the patient's own information: who looked at it or changed it."""
    return events_for(db, user.id, limit)
