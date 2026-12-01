"""Reminders a clinician sends now, to patients they pick on the patient list.

  POST /api/reminders/bulk/preview   {patientIds}  who would get one, and who won't and why. Sends nothing.
  POST /api/reminders/bulk           {patientIds}  send them; each patient's outcome comes back

A bulk reminder is the patient's own daily reminder, sent now: the same message, by the channel and to
the address the patient chose (reminders.py). So a patient is skipped when:
  paused / discharged   nothing is expected of them (lifecycle.py)
  no_reminder           they haven't set up a reminder, so there's nowhere they agreed to be contacted
  sms_disabled          their reminder is by text, and texts are turned off (NOTIFY_SMS=off)
  nothing_today         a rest day, everything done, or only exercises still waiting for a baseline
  reminded_today        they already had one today (their daily one, or an earlier bulk send)
  not_found             not (or no longer) a patient this clinician has full access to; no name is given
A sent reminder counts as today's, so the daily one doesn't follow it. The send re-checks everyone:
the preview can be out of date by the time the clinician confirms.

Each reminder actually tried is in the audit log ("reminder.sent", with the channel and the outcome).
With NOTIFY_MODE=off nothing leaves the server: outcomes are "not_sent", and nothing is marked as sent.
"""

from zoneinfo import ZoneInfo
import logging
import uuid

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import select

from .core import clock
from .core.schemas import CamelModel
from .audit import record
from .access import visible_patients
from .deps import get_db, require_clinician
from .models import Patient, User
from .notify import SendError, get_sender
from .patient_api import today_view
from .reminders import Reminder, reminder_message

LOGGER = logging.getLogger("movemint.bulk_reminders")
router = APIRouter(prefix="/api")
MAX_PATIENTS = 500
# The order skipped patients are listed in: the ones a clinician might act on first.
SKIP_REASONS = ("no_reminder", "sms_disabled", "paused", "discharged", "nothing_today", "reminded_today", "not_found")


class BulkIn(CamelModel):
    patient_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=MAX_PATIENTS)


def assess(db, clinician, patient_ids, now, sms_enabled=True):
    """For each chosen patient, in the order given (duplicates once):
    (id, user or None, patient or None, reason or None, message or None). reason None = will be sent."""
    ids = list(dict.fromkeys(patient_ids))
    rows = {user.id: (user, patient) for user, patient in db.execute(
        select(User, Patient).join(Patient, Patient.user_id == User.id)
        .where(User.id.in_([i for i, access in visible_patients(db, clinician).items() if access == "full"]),
               User.id.in_(ids)))}
    for patient_id in ids:
        if patient_id not in rows:
            yield patient_id, None, None, "not_found", None
            continue
        user, patient = rows[patient_id]
        if patient.status != "active":
            yield patient_id, user, patient, patient.status, None
            continue
        if patient.reminder_time is None or not patient.reminder_destination:
            yield patient_id, user, patient, "no_reminder", None
            continue
        if patient.reminder_channel == "sms" and not sms_enabled:
            yield patient_id, user, patient, "sms_disabled", None
            continue
        if patient.reminder_last_sent_on == local_day(patient, now):
            yield patient_id, user, patient, "reminded_today", None
            continue
        plan = today_view(db, user, patient, now)["plan"]
        open_items = [item for item in plan if item["status"] in ("next", "later")]
        message = reminder_message(user, open_items, patient.reminder_channel)
        if message is None:
            yield patient_id, user, patient, "nothing_today", None
            continue
        yield patient_id, user, patient, None, (message, len(open_items), sum(i["minutes"] for i in open_items))


def local_day(patient, now):
    return now.astimezone(ZoneInfo(patient.timezone)).date()


def who(patient_id, user):
    return {"id": str(patient_id), "firstName": user.first_name if user else None}


def skipped_view(patient_id, user, reason):
    return {**who(patient_id, user), "reason": reason}


def by_reason(entries):
    return sorted(entries, key=lambda e: (SKIP_REASONS.index(e["reason"]), (e["firstName"] or "").lower()))


@router.post("/reminders/bulk/preview")
def preview(body: BulkIn, clinician=Depends(require_clinician), db=Depends(get_db), sender=Depends(get_sender)):
    now = clock.utcnow()
    will_send, skipped = [], []
    for patient_id, user, patient, reason, message in assess(db, clinician, body.patient_ids, now, sender.sms_enabled):
        if reason:
            skipped.append(skipped_view(patient_id, user, reason))
        else:
            _, exercises, minutes = message
            will_send.append({**who(patient_id, user), "channel": patient.reminder_channel,
                              "exercises": exercises, "minutes": minutes})
    return {"asOf": now, "notifyMode": sender.mode, "willSend": will_send, "skipped": by_reason(skipped)}


@router.post("/reminders/bulk")
def send(body: BulkIn, clinician=Depends(require_clinician), db=Depends(get_db), sender=Depends(get_sender)):
    now = clock.utcnow()
    results, skipped = [], []
    for patient_id, user, patient, reason, message in list(assess(db, clinician, body.patient_ids, now, sender.sms_enabled)):
        if reason:
            skipped.append(skipped_view(patient_id, user, reason))
            continue
        (subject, text), _, _ = message
        channel = patient.reminder_channel
        try:
            outcome = sender.send(Reminder(channel, patient.reminder_destination, subject, text))
        except SendError as exc:
            LOGGER.warning("Bulk reminder for %s failed: %s", patient_id, exc)
            outcome = "failed"
        else:
            if outcome is None:  # NOTIFY_MODE=off
                outcome = "not_sent"
            else:
                outcome = "sent"
                patient.reminder_last_sent_on = local_day(patient, now)
        record(db, clinician, "reminder.sent", patient_id, channel=channel, outcome=outcome, bulk=True)
        results.append({**who(patient_id, user), "channel": channel, "outcome": outcome})
    db.commit()
    counts = {outcome: sum(r["outcome"] == outcome for r in results) for outcome in ("sent", "failed", "not_sent")}
    return {"asOf": now, "notifyMode": sender.mode, "results": results, "skipped": by_reason(skipped),
            "counts": {**counts, "skipped": len(skipped)}}
