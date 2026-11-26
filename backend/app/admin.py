"""Admin tasks against the database in DATABASE_URL. Run from the repo root.

Add a clinician after creating their account in Cognito (copy the user's "sub" from the console).
--email is where "I feel unwell" alerts about their patients go; running it again for an existing
clinician updates it:
    python -m backend.app.admin add-clinician --first-name Lee --cognito-sub <sub> --email lee@clinic.example

A clinician who lost the phone with their authenticator app ("Lost your phone?" in Settings): after
checking who they are (in person, or by calling the clinic), turn their app off in Cognito and sign them
out everywhere. Their next sign-in asks them to set up a new app. Needs AWS credentials allowed to call
cognito-idp ListUsers, AdminSetUserMFAPreference and AdminUserGlobalSignOut on the pool, and
COGNITO_REGION and COGNITO_USER_POOL_ID:
    python -m backend.app.admin reset-mfa --cognito-sub <sub>
For that to ask for a new app, MFA must be required in the user pool (not optional).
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


def cognito_client(settings):
    import boto3  # here: only reset-mfa needs it (it comes with the Lambda runtime)

    return boto3.client("cognito-idp", region_name=settings.cognito_region)


def reset_mfa(db, settings, cognito_sub, client=None):
    """Turn off a clinician's authenticator app and sign them out everywhere. Returns their User.

    Refuses anyone who isn't a clinician in MoveMint, so a typo can't touch a patient's account.
    """
    user = db.scalar(select(User).where(User.cognito_sub == cognito_sub))
    if user is None or user.role != "clinician":
        raise SystemExit(f"{cognito_sub} isn't a clinician in MoveMint")
    if not settings.cognito_user_pool_id:
        raise SystemExit("COGNITO_USER_POOL_ID isn't set")
    client = client or cognito_client(settings)
    pool = settings.cognito_user_pool_id
    # The pool's username may be the email or the sub; find it by sub, which never changes.
    found = client.list_users(UserPoolId=pool, Filter=f'sub = "{cognito_sub}"', Limit=1).get("Users", [])
    if not found:
        raise SystemExit(f"No Cognito user with sub {cognito_sub} in {pool}")
    username = found[0]["Username"]
    client.admin_set_user_mfa_preference(UserPoolId=pool, Username=username,
                                         SoftwareTokenMfaSettings={"Enabled": False, "PreferredMfa": False})
    # Whoever has the lost phone, or an open browser, is signed out too (refresh tokens revoked).
    client.admin_user_global_sign_out(UserPoolId=pool, Username=username)
    record(db, None, "clinician.mfa_reset", clinicianId=str(user.id))
    db.commit()
    return user


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    clinician = commands.add_parser("add-clinician")
    clinician.add_argument("--first-name", required=True)
    clinician.add_argument("--cognito-sub", required=True)
    clinician.add_argument("--email", help="Where unwell alerts about their patients are emailed")
    reset = commands.add_parser("reset-mfa", help="Turn off a clinician's authenticator app (lost phone)")
    reset.add_argument("--cognito-sub", required=True)
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    with make_sessionmaker(make_engine(settings.database_url))() as db:
        if args.command == "reset-mfa":
            user = reset_mfa(db, settings, args.cognito_sub)
            print(f"Clinician {user.first_name}: authenticator app turned off and signed out everywhere. "
                  "Their next sign-in sets up a new one.")
            return
        user = add_clinician(db, args.first_name, args.cognito_sub, args.email)
        print(f"Clinician {user.first_name}: user {user.id}, alerts to {user.alert_email or '(no email)'}")


if __name__ == "__main__":
    main()
