"""Admin tasks against the database in DATABASE_URL. Run from the repo root.

Add a clinician after creating their account in Cognito (copy the user's "sub" from the console).
--email is where "I feel unwell" alerts about their patients go; running it again for an existing
clinician updates it:
    python -m backend.app.admin add-clinician --first-name Lee --cognito-sub <sub> --email lee@clinic.example

Everyone signs in with a code sent to their email, so there are no passwords or authenticator apps to
reset. In Cognito, create the clinician with their email marked verified and no temporary password
(don't send an invitation); their first sign-in is an email code.
"""

import argparse
import re

from sqlalchemy import select

from .config import Settings
from .db import make_engine, make_sessionmaker
from .audit import record
from .models import User


EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def add_clinician(db, first_name, cognito_sub, email=None):
    if email is not None and not EMAIL.fullmatch(email.strip()):
        raise SystemExit(f"{email!r} isn't an email address")
    email = email.strip() if email else None
    existing = db.scalar(select(User).where(User.cognito_sub == cognito_sub))
    if existing is not None:
        if existing.role != "clinician":
            raise SystemExit(f"{cognito_sub} is already a {existing.role}")
        if email:
            existing.alert_email = email
            db.commit()
        return existing
    user = User(role="clinician", first_name=first_name, cognito_sub=cognito_sub, alert_email=email)
    db.add(user)
    db.flush()
    record(db, None, "clinician.added", clinicianId=str(user.id))
    db.commit()
    return user


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    clinician = commands.add_parser("add-clinician")
    clinician.add_argument("--first-name", required=True)
    clinician.add_argument("--cognito-sub", required=True)
    clinician.add_argument("--email", help="Where unwell alerts about their patients are emailed")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    with make_sessionmaker(make_engine(settings.database_url))() as db:
        user = add_clinician(db, args.first_name, args.cognito_sub, args.email)
        print(f"Clinician {user.first_name}: user {user.id}, alerts to {user.alert_email or '(no email)'}")


if __name__ == "__main__":
    main()
