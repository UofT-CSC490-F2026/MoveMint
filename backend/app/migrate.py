"""Admin tasks as a Lambda handler, for where only Lambda can reach the database (Aurora in the VPC).

Deploy it as a second function from the same image, with CMD ["backend.app.migrate.handler"] and the
same DATABASE_URL. Invoke it from the console or the CLI only; never put it behind CloudFront.

    {"command": "upgrade"}                    alembic upgrade head (the default)
    {"command": "current"}                    the database's migration revision
    {"command": "add-clinician", "firstName": "Lee", "cognitoSub": "<sub from Cognito>", "email": "<optional>"}
    {"command": "reset-mfa", "cognitoSub": "<sub>"}  a clinician lost their phone: turn their authenticator
                                              app off and sign them out (see admin.py; needs a route to Cognito)
    {"command": "seed"}                       fictional dev data; refused unless ALLOW_SEED=true
    {"command": "send-alerts"}                retry unwell alerts that failed (run every few minutes on a
                                              schedule, e.g. an EventBridge rule; uses NOTIFY_MODE)
    {"command": "send-reminders"}             send the daily reminders that are due (every 15 minutes)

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

from .admin import add_clinician, reset_mfa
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
            first, sub = event.get("firstName", "").strip(), event.get("cognitoSub", "").strip()
            if not first or not sub:
                return {"ok": False, "command": name, "error": "firstName and cognitoSub are required"}
            with make_sessionmaker(engine)() as db:
                try:
                    user = add_clinician(db, first, sub, event.get("email") or None)
                except SystemExit as exc:  # the sub belongs to a patient, or the email isn't one
                    return {"ok": False, "command": name, "error": str(exc)}
                return {"ok": True, "command": name, "userId": str(user.id)}
        if name == "reset-mfa":
            sub = event.get("cognitoSub", "").strip()
            if not sub:
                return {"ok": False, "command": name, "error": "cognitoSub is required"}
            with make_sessionmaker(engine)() as db:
                try:
                    user = reset_mfa(db, settings, sub)
                except SystemExit as exc:
                    return {"ok": False, "command": name, "error": str(exc)}
                return {"ok": True, "command": name, "userId": str(user.id)}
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
        return {"ok": False, "command": name, "error": "unknown command"}
    finally:
        engine.dispose()
