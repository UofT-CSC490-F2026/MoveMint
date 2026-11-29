"""Admin tasks against the database in DATABASE_URL, for MoveMint staff. Run from the repo root.

Set up a clinic: it emails its first head an invitation; they sign up in the app with that address and
accept it (clinician_invites.py). Heads then invite the rest of their clinic from the app.
    python -m backend.app.admin create-clinic --name "Maple Street Physio" --head-first-name Lee \\
        --head-email lee@clinic.example

A clinic left with no head who can sign in (the only head left, or lost their email): invite a new one.
    python -m backend.app.admin list-clinics
    python -m backend.app.admin invite-head --clinic <clinic id> --first-name Sam --email sam@clinic.example

The emails use NOTIFY_MODE and APP_URL like the app (off: nothing is sent; log: written to the log).
There is no Cognito console step: everyone signs up themselves and signs in with an emailed code.

add-clinician (create the Cognito user by hand, then add them here) is no longer used: it would make a
clinician with no clinic, who can't see anything.
"""

import argparse
import uuid

from sqlalchemy import func, select

from .audit import record
from .clinician_invites import create_clinician_invite
from .config import Settings
from .db import make_engine, make_sessionmaker
from .deps import ApiError
from .invites import app_url
from .models import Clinic, ClinicMember, ClinicianInvite
from .notify import make_sender

ADD_CLINICIAN_GONE = ("add-clinician is no longer used. Set up a clinic with create-clinic; its head then "
                      "invites clinicians from the app.")


def _base_url(settings):
    url = app_url(settings)
    if url is None:
        raise SystemExit("Set APP_URL (the app's public address) so the invitation can link to it.")
    return url


def _invite(db, clinic, first_name, email, sender, base_url):
    try:
        return create_clinician_invite(db, clinic, first_name, email, "head", None, sender, base_url)
    except ApiError as exc:  # not an email address, or the address already has an open invitation
        db.rollback()
        raise SystemExit(exc.message) from None


def _name(value, what, longest=100):
    value = " ".join((value or "").split())
    if not value or len(value) > longest:
        raise SystemExit(f"{what} must be 1 to {longest} characters")
    return value


def create_clinic(db, name, head_first_name, head_email, sender, base_url):
    """A new clinic and an emailed invitation for its first head (committed). Returns (clinic, invite)."""
    clinic = Clinic(name=_name(name, "The clinic name"))
    db.add(clinic)
    db.flush()
    record(db, None, "clinic.created", clinicId=str(clinic.id))
    invite = _invite(db, clinic, _name(head_first_name, "The head's first name"), head_email, sender, base_url)
    db.commit()
    return clinic, invite


def invite_head(db, clinic_id, first_name, email, sender, base_url):
    """Invite a new head to an existing clinic (committed). Returns the invite."""
    try:
        clinic = db.get(Clinic, uuid.UUID(str(clinic_id)))
    except ValueError:
        clinic = None
    if clinic is None:
        raise SystemExit(f"No clinic {clinic_id}. List them with list-clinics.")
    invite = _invite(db, clinic, _name(first_name, "The first name"), email, sender, base_url)
    db.commit()
    return invite


def list_clinics(db):
    """[{id, name, heads, clinicians, openInvites}], by name. Counts only, no names or addresses."""
    active = ClinicMember.removed_at.is_(None)
    heads = dict(db.execute(select(ClinicMember.clinic_id, func.count()).where(active, ClinicMember.role == "head")
                            .group_by(ClinicMember.clinic_id)).all())
    members = dict(db.execute(select(ClinicMember.clinic_id, func.count()).where(active)
                              .group_by(ClinicMember.clinic_id)).all())
    invites = dict(db.execute(select(ClinicianInvite.clinic_id, func.count())
                              .where(ClinicianInvite.email.is_not(None)).group_by(ClinicianInvite.clinic_id)).all())
    return [{"id": str(c.id), "name": c.name, "heads": heads.get(c.id, 0), "clinicians": members.get(c.id, 0),
             "openInvites": invites.get(c.id, 0)} for c in db.scalars(select(Clinic).order_by(Clinic.name))]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-clinic", help="a new clinic, and an invitation for its first head")
    create.add_argument("--name", required=True)
    create.add_argument("--head-first-name", required=True)
    create.add_argument("--head-email", required=True)
    head = commands.add_parser("invite-head", help="invite a new head to an existing clinic")
    head.add_argument("--clinic", required=True, help="the clinic's id (see list-clinics)")
    head.add_argument("--first-name", required=True)
    head.add_argument("--email", required=True)
    commands.add_parser("list-clinics")
    commands.add_parser("add-clinician", help="no longer used")
    args, _ = parser.parse_known_args(argv)
    if args.command == "add-clinician":
        raise SystemExit(ADD_CLINICIAN_GONE)
    settings = Settings.from_env()
    with make_sessionmaker(make_engine(settings.database_url))() as db:
        if args.command == "list-clinics":
            for clinic in list_clinics(db):
                print(f"{clinic['id']}  {clinic['name']}  heads: {clinic['heads']}, members: {clinic['clinicians']}, "
                      f"open invitations: {clinic['openInvites']}")
            return
        sender, base_url = make_sender(settings), _base_url(settings)
        if args.command == "create-clinic":
            clinic, invite = create_clinic(db, args.name, args.head_first_name, args.head_email, sender, base_url)
            print(f"Clinic {clinic.name}: {clinic.id}. Head invitation {invite.id}: {invite.delivery}.")
        else:
            invite = invite_head(db, args.clinic, args.first_name, args.email, sender, base_url)
            print(f"Head invitation {invite.id}: {invite.delivery}.")


if __name__ == "__main__":
    main()
