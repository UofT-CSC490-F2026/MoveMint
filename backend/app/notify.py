"""'I feel unwell' alerts: who is told, what they're told, and how it's sent.

When a patient reports feeling unwell (patient_api.report_unwell), alerts are written to the alerts
table (an outbox) and sent straight away:
  - their clinician, by email (users.alert_email), always if they have one;
  - their emergency contact, only if the patient agreed (patients.notify_contact_when_unwell; for a
    possible fall, the opt-in on that session's safety screen): by email when the contact has an email
    address, else by text when NOTIFY_SMS is on and the number can be texted, else skipped.

How they're sent is NOTIFY_MODE (config.py):
  off  record them only; nothing leaves the server (the default, so nothing is sent by accident)
  log  write each message to the log instead of sending it (local development)
  aws  email with Amazon SES (from NOTIFY_FROM_EMAIL) and text with Amazon SNS
NOTIFY_SMS=off (the default) turns every text off, whatever the mode: senders refuse them.

A report waits for its alerts, so that path is kept short: one quick try per alert (2 s to connect, 3 s
to read, no retries) and no new send after SEND_BUDGET seconds. Whatever wasn't tried stays pending.
Failed and pending alerts are retried by the "send-alerts" command (migrate.py), for a schedule to run,
with longer timeouts and retries. Messages
carry no more health detail than needed: the clinician gets what was reported; the emergency contact
only that the patient said they feel unwell and the time.
"""

from datetime import timedelta
import logging
import re
import time
from zoneinfo import ZoneInfo

from fastapi import Request
from sqlalchemy import select

from .models import Alert, Patient, User

LOGGER = logging.getLogger("movemint.notify")
MAX_ATTEMPTS = 5
RETRY_WINDOW = timedelta(hours=24)  # older alerts aren't retried: the moment has passed
# A report's alerts start sending only within this many seconds, so the patient's request stays well under
# the app's 15 s limit for a fall report (one quick send can still take 5 s after it).
SEND_BUDGET = 4.0
# boto3 client settings. QUICK: someone is waiting on the request. PATIENT: scheduled jobs.
QUICK = {"connect_timeout": 2, "read_timeout": 3, "retries": {"mode": "standard", "total_max_attempts": 1}}
PATIENT = {"connect_timeout": 3, "read_timeout": 5, "retries": {"mode": "standard", "total_max_attempts": 3}}


def _clock():
    return time.monotonic()


# ------------------------------------------------------------------------------------------------ senders

class SendError(Exception):
    pass


class Sender:
    """sms_enabled is NOTIFY_SMS: with it off, a text is refused (SendError) rather than sent or logged."""

    mode = None

    def __init__(self, *, sms_enabled=False):
        self.sms_enabled = sms_enabled

    def check(self, message):
        if message.channel == "sms" and not self.sms_enabled:
            raise SendError("Texts are turned off (NOTIFY_SMS=off).")


class OffSender(Sender):
    """NOTIFY_MODE=off: nothing is sent; alerts stay pending (and are honestly reported as not sent)."""

    mode = "off"

    def send(self, alert):
        return None


class LogSender(Sender):
    mode = "log"

    def send(self, alert):
        self.check(alert)
        LOGGER.info("ALERT (not sent, NOTIFY_MODE=log) %s by %s to %s: %s%s", alert.recipient, alert.channel,
                    alert.destination, f"[{alert.subject}] " if alert.subject else "", alert.body)
        return "logged"


class AwsSender(Sender):
    """SES for email, SNS for text. Clients are made on first use (boto3 comes with the Lambda runtime)."""

    mode = "aws"

    def __init__(self, from_email, *, ses=None, sns=None, sms_enabled=False, quick=False, strip_plus=False):
        super().__init__(sms_enabled=sms_enabled)
        if not from_email:
            raise ValueError("NOTIFY_MODE=aws needs NOTIFY_FROM_EMAIL (a verified SES sender)")
        self.from_email = from_email
        self.strip_plus = strip_plus
        self._ses, self._sns = ses, sns
        self.client_settings = QUICK if quick else PATIENT

    def _client(self, name):
        import boto3
        from botocore.config import Config

        return boto3.client(name, config=Config(**self.client_settings))

    def send(self, alert):
        self.check(alert)
        try:
            if alert.channel == "email":
                self._ses = self._ses or self._client("ses")
                body = {"Text": {"Data": alert.body, "Charset": "UTF-8"}}
                html = getattr(alert, "html", None)  # invites have one (a large Start button); alerts don't
                if html:
                    body["Html"] = {"Data": html, "Charset": "UTF-8"}
                to = without_plus(alert.destination) if self.strip_plus else alert.destination
                self._ses.send_email(
                    Source=self.from_email, Destination={"ToAddresses": [to]},
                    Message={"Subject": {"Data": alert.subject or "MoveMint", "Charset": "UTF-8"}, "Body": body})
            else:
                self._sns = self._sns or self._client("sns")
                self._sns.publish(PhoneNumber=alert.destination, Message=alert.body, MessageAttributes={
                    "AWS.SNS.SMS.SMSType": {"DataType": "String", "StringValue": "Transactional"}})
        except Exception as exc:  # boto3/botocore errors, timeouts: retried later
            raise SendError(f"{type(exc).__name__}: {exc}") from exc
        return "sent"


def without_plus(email):
    """name+demo@x -> name@x. Demo only (EMAIL_STRIP_PLUS): test accounts share one verified inbox."""
    local, at, domain = email.partition("@")
    return local.split("+", 1)[0] + at + domain if at else email


def make_sender(settings, *, quick=False):
    """quick: for the API, where someone waits on each send. Scheduled jobs (migrate.py) leave it off."""
    if settings.notify_mode == "aws":
        return AwsSender(settings.notify_from_email, sms_enabled=settings.notify_sms, quick=quick,
                         strip_plus=settings.email_strip_plus)
    if settings.notify_mode == "log":
        return LogSender(sms_enabled=settings.notify_sms)
    return OffSender(sms_enabled=settings.notify_sms)


def get_sender(request: Request):
    return request.app.state.sender


# ----------------------------------------------------------------------------------------------- messages

def textable(phone):
    """A phone number as E.164 for texting (+14165550142), or None. Plain 10-digit numbers are North American."""
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if phone.strip().startswith("+"):
        return f"+{digits}" if 8 <= len(digits) <= 15 else None
    if len(digits) == 10:
        return f"+1{digits}"
    if len(digits) == 11 and digits.startswith("1"):
        return f"+{digits}"
    return None


def exercise_name(exercise_id):
    return exercise_id.replace("_", " ").capitalize() if exercise_id else None


def _local(moment, tz):
    from .patient_api import as_utc  # here to avoid an import cycle

    return as_utc(moment).astimezone(tz)


def _when(report, tz):
    local = _local(report.reported_at, tz)
    hour = local.strftime("%I").lstrip("0")
    return f"{hour}:{local:%M} {'a.m.' if local.hour < 12 else 'p.m.'} on {local:%A, %B} {local.day}"


def clinician_message(report, user, patient, tz, zone_name=None):
    """(subject, body) for the clinician: what was reported, and how to reach the emergency contact.
    The time is in tz: the clinician's own zone when they chose one, else the patient's."""
    exercise = exercise_name(report.exercise_id)
    if (report.details or {}).get("kind") == "suspected_fall":
        outcome = "asked for help" if report.details["resolution"] == "requested_help" else "did not answer the 90-second check-in"
        return (f"MoveMint: possible fall for {user.first_name}",
                f"MoveMint detected a possible fall for {user.first_name} at {_when(report, tz)} "
                f"({zone_name or patient.timezone}). They {outcome}. This is an unconfirmed camera detection. "
                f"Please check on them. Open MoveMint to see and acknowledge the report.")
    lines = [f"{user.first_name} reported feeling unwell at {_when(report, tz)} ({zone_name or patient.timezone})"
             + (f", during {exercise}." if exercise else ".")]
    note = (report.details or {}).get("note")
    if note:
        lines.append(f"Their note: “{note}”")
    if patient.emergency_contact_name:
        relation = f" ({patient.emergency_contact_relationship})" if patient.emergency_contact_relationship else ""
        email = f", {patient.emergency_contact_email}" if patient.emergency_contact_email else ""
        lines.append(f"Emergency contact: {patient.emergency_contact_name}{relation}, "
                     f"{patient.emergency_contact_phone}{email}.")
    lines.append("Open MoveMint to see the report and acknowledge it.")
    return f"MoveMint: {user.first_name} felt unwell", "\n\n".join(lines)


def contact_subject(report, user):
    if (report.details or {}).get("kind") == "suspected_fall":
        return f"MoveMint: possible fall for {user.first_name}"
    return f"MoveMint: {user.first_name} reported feeling unwell"


def contact_email(report, user, tz):
    """The email to the emergency contact: the text, and why they're getting it."""
    return (f"{contact_message(report, user, tz)}\n\n"
            f"You're getting this because {user.first_name} named you as their emergency contact in MoveMint "
            f"and agreed that you'd be told. MoveMint does not call emergency services.")


def contact_message(report, user, tz):
    """A short message for the emergency contact: no health details beyond the report itself."""
    local = _local(report.reported_at, tz)
    hour = local.strftime("%I").lstrip("0")
    if (report.details or {}).get("kind") == "suspected_fall":
        return (f"MoveMint: possible fall during {user.first_name}'s exercises at "
                f"{hour}:{local:%M} {'a.m.' if local.hour < 12 else 'p.m.'} "
                f"This is unconfirmed. Please check on {user.first_name}.")
    # "a.m." ends the sentence too, so no second full stop.
    return (f"MoveMint: {user.first_name} reported feeling unwell during their exercises at "
            f"{hour}:{local:%M} {'a.m.' if local.hour < 12 else 'p.m.'} Please check on {user.first_name}.")


# --------------------------------------------------------------------------------------- queue and deliver

def contact_channel(patient, sms_enabled):
    """How the emergency contact is told: (channel, destination, why it can't be sent or None).
    Email if they have an address; else a text when texts are on and the number can be texted."""
    if patient.emergency_contact_email:
        return "email", patient.emergency_contact_email, None
    if not sms_enabled:
        return "email", None, "The emergency contact has no email address."
    phone = textable(patient.emergency_contact_phone)
    return "sms", phone, None if phone else "The emergency contact's number can't be texted."


def contact_reachable(patient, sms_enabled):
    return bool(patient.emergency_contact_name) and contact_channel(patient, sms_enabled)[2] is None


def queue_unwell_alerts(db, report, user, patient, sms_enabled=False):
    """Write the alerts for one unwell report (not committed). Returns them."""
    tz = ZoneInfo(patient.timezone)
    alerts = []
    clinician = db.get(User, patient.clinician_id) if patient.clinician_id else None
    if clinician is not None:
        zone = clinician.timezone or patient.timezone
        subject, body = clinician_message(report, user, patient, ZoneInfo(zone), zone)
        alerts.append(Alert(unwell_report_id=report.id, patient_id=user.id, recipient="clinician", channel="email",
                            destination=clinician.alert_email, subject=subject, body=body,
                            status="pending" if clinician.alert_email else "skipped",
                            last_error=None if clinician.alert_email else "The clinician has no alert email.",
                            attempts=0))
    details = report.details or {}
    consent = details.get("notify_contact", False) if details.get("kind") == "suspected_fall" else patient.notify_contact_when_unwell
    if consent and patient.emergency_contact_name:
        channel, destination, problem = contact_channel(patient, sms_enabled)
        email = channel == "email"
        alerts.append(Alert(unwell_report_id=report.id, patient_id=user.id, recipient="emergency_contact",
                            channel=channel, destination=destination,
                            subject=contact_subject(report, user) if email else None,
                            body=contact_email(report, user, tz) if email else contact_message(report, user, tz),
                            status="skipped" if problem else "pending", last_error=problem, attempts=0))
    db.add_all(alerts)
    return alerts


def deliver(db, alerts, sender, now, budget=None):
    """Try to send each pending or failed alert once, and commit. A failure never raises: it's recorded.
    budget: seconds after which no new send starts; the rest keep their status, for send-alerts to retry."""
    started = _clock()
    for alert in alerts:
        if alert.status not in ("pending", "failed"):
            continue
        if budget is not None and _clock() - started >= budget:
            LOGGER.warning("Alert %s to %s left for send-alerts: out of time", alert.id, alert.recipient)
            continue
        try:
            outcome = sender.send(alert)
        except SendError as exc:
            alert.attempts += 1
            alert.status, alert.last_error = "failed", str(exc)[:1000]
            LOGGER.warning("Alert %s to %s failed: %s", alert.id, alert.recipient, exc)
            continue
        if outcome is None:  # NOTIFY_MODE=off
            continue
        alert.attempts += 1
        alert.status, alert.sent_at, alert.last_error = outcome, now, None
    db.commit()
    return alerts


def retry_alerts(db, sender, now):
    """Try failed and pending alerts again (the "send-alerts" command). Returns how many were tried."""
    due = list(db.scalars(select(Alert).where(Alert.status.in_(("pending", "failed")),
                                              Alert.attempts < MAX_ATTEMPTS,
                                              Alert.created_at >= now - RETRY_WINDOW)
                          .order_by(Alert.id)))
    for alert in due:  # the patient's main clinician may have changed since: send to whoever it is now
        if alert.recipient == "clinician":
            patient = db.get(Patient, alert.patient_id)
            clinician = db.get(User, patient.clinician_id) if patient and patient.clinician_id else None
            if clinician is not None and clinician.alert_email:
                alert.destination = clinician.alert_email
    deliver(db, due, sender, now)
    return len(due)


def alert_view(alert):
    from .patient_api import as_utc  # here to avoid an import cycle

    return {"to": alert.recipient, "channel": alert.channel, "status": alert.status,
            "sentAt": as_utc(alert.sent_at), "error": alert.last_error}
