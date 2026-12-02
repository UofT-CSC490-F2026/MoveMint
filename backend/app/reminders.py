"""Daily reminders: "Your exercises for today are ready", by email or text, at a time the patient picks.

  GET /api/me/reminder    {enabled, time: "09:00", channel: "email"|"sms", destination}
  PUT /api/me/reminder    the same; enabled false turns it off (and forgets where to send it)

The migrate handler's {"command": "send-reminders"} sends them. Run it every 15 minutes on a schedule.
A patient gets at most one a day, between their time and SEND_WINDOW after it (so a job that was down
doesn't text at midnight), and only when there's something to do today: not on a rest day, not once
everything is done, not for exercises still waiting to be introduced in clinic. Sent with the same
NOTIFY_MODE as unwell alerts (notify.py); with it off, nothing is sent or marked sent. With NOTIFY_SMS=off,
a text reminder can't be chosen (422 sms_disabled), and one saved earlier is skipped, not deleted.
Clinicians can also send this reminder now, to patients they pick (bulk_reminders.py).
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from http import HTTPStatus
import logging
import re
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import Field, model_validator
from sqlalchemy import select

from .core.schemas import CamelModel
from .audit import record
from .baselines import current_baselines
from .deps import ApiError, get_db
from .models import Patient, User
from .notify import SendError, get_sender, textable
from .patient_api import get_patient, today_view

LOGGER = logging.getLogger("movemint.reminders")
router = APIRouter(prefix="/api")
SEND_WINDOW = timedelta(hours=3)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class ReminderIn(CamelModel):
    enabled: bool
    time: str | None = Field(None, description="HH:MM, the patient's local time")
    channel: Literal["email", "sms"] | None = None
    destination: str | None = Field(None, max_length=254)

    @model_validator(mode="after")
    def _complete(self):
        if not self.enabled:
            return self
        if not self.time or not HHMM.fullmatch(self.time):
            raise ValueError("time must be HH:MM, e.g. 09:00")
        if self.channel is None or not self.destination:
            raise ValueError("channel and destination are needed to send a reminder")
        self.destination = self.destination.strip()
        if self.channel == "email" and not EMAIL.fullmatch(self.destination):
            raise ValueError("destination should be an email address")
        if self.channel == "sms":
            number = textable(self.destination)
            if number is None:
                raise ValueError("destination should be a phone number we can text, e.g. 416-555-0142")
            self.destination = number
        return self


def reminder_view(patient):
    if patient.reminder_time is None:
        return {"enabled": False, "time": None, "channel": None, "destination": None}
    return {"enabled": True, "time": patient.reminder_time.strftime("%H:%M"), "channel": patient.reminder_channel,
            "destination": patient.reminder_destination}


@router.get("/me/reminder")
def get_reminder(context=Depends(get_patient)):
    return reminder_view(context[1])


@router.put("/me/reminder")
def set_reminder(body: ReminderIn, context=Depends(get_patient), db=Depends(get_db), sender=Depends(get_sender)):
    user, patient = context
    if body.enabled and body.channel == "sms" and not sender.sms_enabled:
        raise ApiError(HTTPStatus.UNPROCESSABLE_ENTITY, "Reminders can't be sent by text. Choose email instead.",
                       "sms_disabled")
    if body.enabled:
        hour, minute = map(int, body.time.split(":"))
        patient.reminder_time = time(hour, minute)
        patient.reminder_channel, patient.reminder_destination = body.channel, body.destination
    else:
        patient.reminder_time = patient.reminder_channel = patient.reminder_destination = None
    record(db, user, "reminder.changed", user.id, enabled=body.enabled, channel=body.channel if body.enabled else None)
    db.commit()
    return reminder_view(patient)


# -------------------------------------------------------------------------------------------------- sending

@dataclass
class Reminder:
    """What a sender needs (the same attributes as an Alert)."""

    channel: str
    destination: str
    subject: str | None
    body: str
    recipient: str = "patient"


def reminder_message(user, open_items, channel):
    """None when there's nothing to remind about; else (subject, body)."""
    if not open_items:
        return None
    count = len(open_items)
    minutes = sum(item["minutes"] for item in open_items)
    what = f"{count} exercise{'s' if count != 1 else ''}"
    body = f"MoveMint: Hello {user.first_name}. Your {what} for today {'are' if count != 1 else 'is'} ready, about {minutes} minutes."
    if channel == "email":
        body += "\n\nOpen MoveMint when you're ready. To stop these reminders, go to Help in MoveMint."
        return f"Your {what} for today", body
    return None, body


def due_reminders(db, now):
    """(user, patient, local day) for everyone whose reminder time has come today and wasn't sent yet."""
    rows = db.execute(select(User, Patient).join(Patient, Patient.user_id == User.id)
                      .where(Patient.reminder_time.is_not(None))).all()
    for user, patient in rows:
        local = now.astimezone(ZoneInfo(patient.timezone))
        if patient.status != "active":  # paused or discharged (lifecycle.py)
            continue
        start = datetime.combine(local.date(), patient.reminder_time, tzinfo=local.tzinfo)
        if not start <= local < start + SEND_WINDOW or patient.reminder_last_sent_on == local.date():
            continue
        yield user, patient, local.date()


def send_reminders(db, sender, now):
    """Send the reminders that are due. Returns {"sent": n, "skipped": n, "failed": n}."""
    counts = {"sent": 0, "skipped": 0, "failed": 0}
    if sender.mode == "off":
        return counts
    for user, patient, day in list(due_reminders(db, now)):
        if patient.reminder_channel == "sms" and not sender.sms_enabled:
            counts["skipped"] += 1  # not marked as sent: it goes again if texts are turned back on
            continue
        plan = today_view(db, user, patient, now)["plan"]
        open_items = [item for item in plan if item["status"] in ("next", "later")]
        message = reminder_message(user, open_items, patient.reminder_channel)
        if message is None:  # rest day, all done, or everything still locked: no reminder today
            patient.reminder_last_sent_on = day
            counts["skipped"] += 1
            continue
        subject, body = message
        try:
            sender.send(Reminder(patient.reminder_channel, patient.reminder_destination, subject, body))
        except SendError as exc:
            LOGGER.warning("Reminder for %s failed: %s", user.id, exc)
            counts["failed"] += 1  # tried again on the next run, within the window
            continue
        patient.reminder_last_sent_on = day
        counts["sent"] += 1
    db.commit()
    return counts
