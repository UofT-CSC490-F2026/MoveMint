"""Admin tasks against the database in DATABASE_URL. Run from the repo root.

Add a clinician after creating their account in Cognito (copy the user's "sub" from the console):
    python -m backend.app.admin add-clinician --first-name Lee --cognito-sub <sub>
"""

import argparse

from sqlalchemy import select

from .config import Settings
from .db import make_engine, make_sessionmaker
from .models import User


def add_clinician(db, first_name, cognito_sub):
    existing = db.scalar(select(User).where(User.cognito_sub == cognito_sub))
    if existing is not None:
        if existing.role != "clinician":
            raise SystemExit(f"{cognito_sub} is already a {existing.role}")
        return existing
    user = User(role="clinician", first_name=first_name, cognito_sub=cognito_sub)
    db.add(user)
    db.commit()
    return user


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    clinician = commands.add_parser("add-clinician")
    clinician.add_argument("--first-name", required=True)
    clinician.add_argument("--cognito-sub", required=True)
    args = parser.parse_args(argv)
    with make_sessionmaker(make_engine(Settings.from_env().database_url))() as db:
        user = add_clinician(db, args.first_name, args.cognito_sub)
        print(f"Clinician {user.first_name}: user {user.id}")


if __name__ == "__main__":
    main()
