"""Admin tasks as a Lambda handler, for where only Lambda can reach the database (Aurora in the VPC).

Deploy it as a second function from the same image, with CMD ["backend.app.migrate.handler"] and the
same DATABASE_URL. Invoke it from the console or the CLI only; never put it behind CloudFront.

    {"command": "upgrade"}                    alembic upgrade head (the default)
    {"command": "current"}                    the database's migration revision
    {"command": "create-clinic", "name": "Maple Street Physio", "headFirstName": "Lee", "headEmail": "<email>"}
                                              a clinic, and an emailed invitation for its first head
    {"command": "invite-head", "clinicId": "<id>", "firstName": "Sam", "email": "<email>"}
                                              a new head for a clinic left without one
    {"command": "list-clinics"}               each clinic's id and name, with counts (no names or addresses)
    ("add-clinician" is no longer used: heads invite clinicians from the app.)
    {"command": "seed"}                       fictional dev data; refused unless ALLOW_SEED=true
    {"command": "send-alerts"}                retry unwell alerts that failed (run every few minutes on a
                                              schedule, e.g. an EventBridge rule; uses NOTIFY_MODE)
    {"command": "send-reminders"}             send the daily reminders that are due (every 15 minutes)
    {"command": "forget-invites"}             forget the email addresses of invites that ran out unused
                                              (once a day is enough; listing codes also does it)

    aws lambda invoke --function-name movemint-dev-migrate --payload '{"command":"upgrade"}' \\
        --cli-binary-format raw-in-base64-out out.json
"""

from datetime import datetime, timezone
import logging
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext

from .admin import ADD_CLINICIAN_GONE, create_clinic, invite_head, list_clinics
from .config import Settings
from .db import make_engine, make_sessionmaker
from .notify import make_sender, retry_alerts

LOGGER = logging.getLogger("movemint.migrate")
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def _current(engine):
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def handler(event, context=None, *, environ=None):
    event = event or {}
    env = os.environ if environ is None else environ
    settings = Settings.from_env(env)
    engine = make_engine(settings.database_url)
    name = event.get("command", "upgrade")
    try:
        if name == "upgrade":
            before = _current(engine)
            with engine.begin() as connection:
                config = Config(str(ALEMBIC_INI))
                config.attributes["connection"] = connection
                config.attributes["configure_logger"] = False
                command.upgrade(config, "head")
            after = _current(engine)
            LOGGER.info("Migrated %s -> %s", before, after)
            return {"ok": True, "command": name, "from": before, "revision": after}
        if name == "current":
            return {"ok": True, "command": name, "revision": _current(engine)}
        if name == "add-clinician":
            return {"ok": False, "command": name, "error": ADD_CLINICIAN_GONE}
        if name == "list-clinics":
            with make_sessionmaker(engine)() as db:
                return {"ok": True, "command": name, "clinics": list_clinics(db)}
        if name in ("create-clinic", "invite-head"):
            from .invites import app_url
            base_url = app_url(settings)
            if base_url is None:
                return {"ok": False, "command": name, "error": "Set APP_URL so the invitation can link to the app."}
            with make_sessionmaker(engine)() as db:
                try:
                    if name == "create-clinic":
                        clinic, invite = create_clinic(db, event.get("name"), event.get("headFirstName"),
                                                       event.get("headEmail") or "", make_sender(settings), base_url)
                        return {"ok": True, "command": name, "clinicId": str(clinic.id), "inviteId": str(invite.id),
                                "delivery": invite.delivery}
                    invite = invite_head(db, event.get("clinicId"), event.get("firstName"), event.get("email") or "",
                                         make_sender(settings), base_url)
                    return {"ok": True, "command": name, "inviteId": str(invite.id), "delivery": invite.delivery}
                except SystemExit as exc:  # a missing or bad field, or the address can't be invited
                    return {"ok": False, "command": name, "error": str(exc)}
        if name == "seed":
            if env.get("ALLOW_SEED", "").lower() != "true":
                return {"ok": False, "command": name, "error": "seed is off; set ALLOW_SEED=true (dev only)"}
            from .seed import seed
            with make_sessionmaker(engine)() as db:
                margaret = seed(db)
                return {"ok": True, "command": name, "margaretId": str(margaret.id)}
        if name == "send-alerts":
            with make_sessionmaker(engine)() as db:
                tried = retry_alerts(db, make_sender(settings), datetime.now(timezone.utc))
                return {"ok": True, "command": name, "tried": tried, "mode": settings.notify_mode}
        if name == "send-reminders":
            from .reminders import send_reminders
            with make_sessionmaker(engine)() as db:
                counts = send_reminders(db, make_sender(settings), datetime.now(timezone.utc))
                return {"ok": True, "command": name, "mode": settings.notify_mode, **counts}
        if name == "forget-invites":
            from .invites import forget_invites_now
            with make_sessionmaker(engine)() as db:
                return {"ok": True, "command": name, "forgotten": forget_invites_now(db)}
        return {"ok": False, "command": name, "error": "unknown command"}
    finally:
        engine.dispose()
