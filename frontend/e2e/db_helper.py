"""What the e2e tests read from or add to movemint_e2e. Prints JSON. Called by e2e/fixtures.js.

    world                          a new clinic of its own for one test (see make_world)
    code <clinician_sub> <state>   a referral code: active, used or expired
    invite-code <email>            the code an emailed invite to this address carries
    outbox <patient_sub>           alerts written for this patient (NOTIFY_MODE=log sends nothing)
    forget-baseline <patient_sub> <exercise_id>   locks an exercise until it's introduced in clinic again
"""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import delete, select  # noqa: E402

from backend.app.access import membership  # noqa: E402
from backend.app.db import make_engine, make_sessionmaker  # noqa: E402
from backend.app.models import Alert, Baseline, Clinic, Patient, ReferralCode, User  # noqa: E402
from backend.app.seed import MARGARET_PLAN, SHORT_PLAN, _care_team, _clinician, _patient  # noqa: E402

NOW = datetime.now(timezone.utc)


def _person(user, email):
    return {"id": str(user.id), "sub": user.cognito_sub, "email": email, "firstName": user.first_name}


def _code(db, clinician, **fields):
    fields = {"expires_at": NOW + timedelta(days=14), **fields}
    code = ReferralCode(code=secrets.token_hex(4).upper(), clinician_id=clinician.id,
                        clinic_id=membership(db, clinician).clinic_id, **fields)
    db.add(code)
    return code


def make_world(db):
    """Head Hana; clinicians Cole and Vi; patient Pat (main Cole, Vi view only, Hana not on the team) with
    an emergency contact who is told when Pat feels unwell; patient Quinn (main Hana); a code of Cole's."""
    tag = secrets.token_hex(4)
    email = lambda who: f"{who}-{tag}@e2e.example"  # noqa: E731
    clinic = Clinic(name=f"E2E clinic {tag}")
    db.add(clinic)
    db.flush()
    people = {}
    for name, role in (("Hana", "head"), ("Cole", "clinician"), ("Vi", "clinician")):
        user = _clinician(db, f"e2e-{tag}-{name.lower()}", name, clinic, role)
        user.alert_email = email(name.lower())
        people[name.lower()] = user
    pat = _patient(db, f"e2e-{tag}-pat", "Pat", 1950, MARGARET_PLAN)
    quinn = _patient(db, f"e2e-{tag}-quinn", "Quinn", 1946, SHORT_PLAN)
    _care_team(db, pat, people["cole"], (people["vi"], "view"))
    _care_team(db, quinn, people["hana"])
    details = db.get(Patient, pat.id)
    details.emergency_contact_name, details.emergency_contact_phone = "Dana", "416-555-0199"
    details.emergency_contact_email, details.notify_contact_when_unwell = email("dana"), True
    code = _code(db, people["cole"])
    db.commit()
    people.update(pat=pat, quinn=quinn)
    return {"tag": tag, "clinic": clinic.name, "code": code.code, "contactEmail": email("dana"),
            "people": {key: _person(user, email(key)) for key, user in people.items()}}


def add_code(db, clinician_sub, state):
    clinician = db.scalar(select(User).where(User.cognito_sub == clinician_sub))
    fields = {"expired": {"expires_at": NOW - timedelta(days=1)},
              "used": {"redeemed_at": NOW, "patient_id": clinician.id},
              "active": {}}[state]
    code = _code(db, clinician, **fields)
    db.commit()
    return {"code": code.code}


def invite_code(db, email):
    code = db.scalar(select(ReferralCode.code).where(ReferralCode.invite_email == email.lower())
                     .order_by(ReferralCode.created_at.desc()))
    return {"code": code}


def outbox(db, patient_sub):
    alerts = db.scalars(select(Alert).join(User, User.id == Alert.patient_id)
                        .where(User.cognito_sub == patient_sub).order_by(Alert.id)).all()
    return [{"recipient": a.recipient, "channel": a.channel, "destination": a.destination, "status": a.status,
             "subject": a.subject, "body": a.body} for a in alerts]


def forget_baseline(db, patient_sub, exercise_id):
    patient_id = db.scalar(select(User.id).where(User.cognito_sub == patient_sub))
    db.execute(delete(Baseline).where(Baseline.patient_id == patient_id, Baseline.exercise_id == exercise_id))
    db.commit()
    return {}


COMMANDS = {"world": make_world, "code": add_code, "invite-code": invite_code, "outbox": outbox,
            "forget-baseline": forget_baseline}


def main(argv):
    with make_sessionmaker(make_engine(os.environ["DATABASE_URL"]))() as db:
        print(json.dumps(COMMANDS[argv[0]](db, *argv[1:])))


if __name__ == "__main__":
    main(sys.argv[1:])
