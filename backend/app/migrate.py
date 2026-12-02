"""Migrations, scheduled jobs and admin commands, from one command line.

In prod (EC2, infra/DEPLOYMENT.md): python -m backend.app.migrate <command> '<json options>', printing JSON
on its last line (infra/scripts/demo_users.py reads it). Deploys run `upgrade`; systemd timers run
`send-alerts`, `send-reminders` and `forget-invites`. `handler` takes the same commands as a Lambda event,
kept for a Lambda deployment that isn't built. Never put either behind CloudFront.

    {"command": "upgrade"}                    alembic upgrade head (the default)
    {"command": "current"}                    the database's migration revision
    {"command": "create-clinic", "name": "Maple Street Physio", "headFirstName": "Lee", "headEmail": "<email>"}
                                              a clinic, and an emailed invitation for its first head
    {"command": "invite-head", "clinicId": "<id>", "firstName": "Sam", "email": "<email>"}
                                              a new head for a clinic left without one
    {"command": "list-clinics"}               each clinic's id and name, with counts (no names or addresses)
    ("add-clinician" is no longer used: heads invite clinicians from the app.)
    {"command": "seed"}                       fictional dev data; refused unless ALLOW_SEED=true
    {"command": "seed-demo", "clinicId": "<id>"}
                                              fictional patients with two weeks of results, under the clinic's
                                              head (who must have signed in); nobody can sign in as them
    {"command": "inventory"}                  every clinic and user: role, clinic, care team, data counts
    {"command": "seed-users", "clinic": "...", "users": [{"sub", "email", "firstName", "role", ...}]}
                                              demo accounts people can sign in as (users_admin.seed_users);
                                              run through infra/scripts/demo_users.py, which makes the logins
    {"command": "relink-users", "users": [{"oldSub", "newSub"}]}
                                              after a restore into a new Cognito pool (demo_users.py relink)
    {"command": "remove-user", "cognitoSub": "<sub>"}
                                              a patient and their data, or a clinician from their clinic
    {"command": "send-alerts"}                retry unwell alerts that failed (every 5 minutes; uses NOTIFY_MODE)
    {"command": "send-reminders"}             send the daily reminders that are due (every 15 minutes)
    {"command": "forget-invites"}             forget the email addresses of invites that ran out unused
                                              (once a day is enough; listing codes also does it)

"""

from datetime import datetime, timezone
import logging
import os

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext

from .admin import ADD_CLINICIAN_GONE, create_clinic, invite_head, list_clinics
from .config import Settings
from .core.paths import ALEMBIC_INI
from .db import make_engine, make_sessionmaker
from .notify import make_sender, retry_alerts

LOGGER = logging.getLogger("movemint.migrate")


def _current(engine):
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def _processor(settings, env):
    """The app's session storage, to delete a removed patient's recordings. No models are loaded."""
    from data_pipeline.shared.config import FrontendConfig
    from .sessions import SessionProcessor
    return SessionProcessor(FrontendConfig.load(settings.frontend_config, environ=env), analysis=False)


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
        if name == "seed-demo":
            from .seed import seed_demo
            with make_sessionmaker(engine)() as db:
                try:
                    head, added = seed_demo(db, event.get("clinicId"))
                except SystemExit as exc:
                    return {"ok": False, "command": name, "error": str(exc)}
                return {"ok": True, "command": name, "careTeamOf": head.first_name, "added": added}
        if name in ("inventory", "seed-users", "relink-users", "remove-user"):
            from .users_admin import inventory, relink_users, remove_user, seed_users
            with make_sessionmaker(engine)() as db:
                try:
                    if name == "inventory":
                        return {"ok": True, "command": name, **inventory(db)}
                    if name == "seed-users":
                        return {"ok": True, "command": name, **seed_users(db, event)}
                    if name == "relink-users":
                        return {"ok": True, "command": name, **relink_users(db, event)}
                    return {"ok": True, "command": name,
                            **remove_user(db, event.get("cognitoSub") or "", _processor(settings, env))}
                except ValueError as exc:
                    db.rollback()
                    return {"ok": False, "command": name, "error": str(exc)}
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


def main(argv=None, *, environ=None):
    """The same commands from a shell, for the demo host (no Lambda there):

        python -m backend.app.migrate send-alerts
        python -m backend.app.migrate create-clinic '{"name": "...", "headFirstName": "...", "headEmail": "..."}'

    Prints the result as JSON; exits 1 when it isn't ok."""
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description="MoveMint admin commands")
    parser.add_argument("command", nargs="?", default="upgrade")
    parser.add_argument("options", nargs="?", default="{}", help="the command's other fields, as a JSON object")
    args = parser.parse_args(argv)
    options = json.loads(args.options)
    if not isinstance(options, dict):
        parser.error("options must be a JSON object")
    logging.basicConfig(level=logging.INFO)
    result = handler({**options, "command": args.command}, environ=environ)
    print(json.dumps(result, default=str))
    sys.exit(0 if result.get("ok") else 1)


if __name__ == "__main__":
    main()
