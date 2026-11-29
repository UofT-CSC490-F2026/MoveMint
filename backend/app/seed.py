"""Dev data. Fictional people, not real patients. Run from the repo root after `alembic upgrade head`:

    python -m backend.app.seed

- Patient Margaret (cognito_sub dev-margaret) with the plan from frontend/src/mocks/today.js,
  clinician Lee and a fictional emergency contact. Her exercises have "carried_over" baselines so
  she can try them at home; delete her sit_to_stand baseline to try recording one as Lee.
- Clinician Lee (cognito_sub dev-clinician), head of the demo clinic "Maple Street Physio (demo)"
- Referral code DEMO2026 from Lee, unused, to try patient sign-up

Safe to run again: it only adds what's missing. With AUTH_MODE=dev, get tokens with
`python -m backend.app.dev_auth token dev-margaret` (or dev-clinician).
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from .config import Settings
from .db import make_engine, make_sessionmaker
from .access import main_clinician_id, membership, set_main_clinician
from .models import Baseline, Clinic, ClinicMember, Patient, PlanItem, ReferralCode, User, new_participant_id

MARGARET_SUB = "dev-margaret"
CLINICIAN_SUB = "dev-clinician"
DEMO_CODE = "DEMO2026"
DEMO_CLINIC = "Maple Street Physio (demo)"
MARGARET_PLAN = [
    {"exercise_id": "calf_raise", "target_reps": 10, "sets": 2, "rest_seconds": 30, "body_position": "standing_with_support",
     "minutes": 3},
    {"exercise_id": "sit_to_stand", "target_reps": 10, "minutes": 3},
    {"exercise_id": "one_leg_stand", "target_seconds": 10, "body_position": "standing_with_support", "minutes": 2},
]


def seed(db):
    """Returns Margaret's user row, creating the dev data that's missing."""
    margaret = db.scalar(select(User).where(User.role == "patient", User.first_name == "Margaret"))
    if margaret is None:
        margaret = User(role="patient", first_name="Margaret", participant_id=new_participant_id())
        db.add(margaret)
        db.flush()
        for position, item in enumerate(MARGARET_PLAN):
            db.add(PlanItem(patient_id=margaret.id, position=position, **item))
            db.add(Baseline(patient_id=margaret.id, exercise_id=item["exercise_id"], method="carried_over",
                            note="Dev data: introduced before the app"))
    if margaret.cognito_sub is None:  # seeded before step 3
        margaret.cognito_sub = MARGARET_SUB
    clinician = db.scalar(select(User).where(User.cognito_sub == CLINICIAN_SUB))
    if clinician is None:
        clinician = User(role="clinician", first_name="Lee", cognito_sub=CLINICIAN_SUB,
                         alert_email="lee@clinic.example")  # .example: never delivered
        db.add(clinician)
        db.flush()
    if membership(db, clinician) is None:
        clinic = Clinic(name=DEMO_CLINIC)
        db.add(clinic)
        db.flush()
        db.add(ClinicMember(clinic_id=clinic.id, user_id=clinician.id, role="head"))
        db.flush()
    # Margaret seeded before migration 0002 already has a backfilled row with no clinician: fill it in.
    details = db.get(Patient, margaret.id)
    if details is None:
        details = Patient(birth_year=1948, user_id=margaret.id)
        db.add(details)
    db.flush()
    if main_clinician_id(db, margaret.id) is None:
        set_main_clinician(db, details, details.clinician_id or clinician.id)
    if details.emergency_contact_name is None:
        details.emergency_contact_name = "Daniel"
        details.emergency_contact_phone = "416-555-0142"  # 555-01xx: reserved fictional numbers
        details.emergency_contact_relationship = "Son"
    if db.get(ReferralCode, DEMO_CODE) is None:
        db.add(ReferralCode(code=DEMO_CODE, clinician_id=clinician.id, clinic_id=membership(db, clinician).clinic_id,
                            expires_at=datetime.now(timezone.utc) + timedelta(days=365)))
    db.commit()
    return margaret


def main():
    with make_sessionmaker(make_engine(Settings.from_env().database_url))() as db:
        margaret = seed(db)
        print(f"Margaret: user {margaret.id}, cognito_sub {margaret.cognito_sub}, "
              f"participant_id {margaret.participant_id}")
        print(f"Clinician Lee: cognito_sub {CLINICIAN_SUB}. Referral code: {DEMO_CODE}")


if __name__ == "__main__":
    main()
