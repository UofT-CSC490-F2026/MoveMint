"""Dev data. Fictional people, not real patients. Run from the repo root after `alembic upgrade head`:

    python -m backend.app.seed

One demo clinic, "Maple Street Physio (demo)":
- Lee (cognito_sub dev-clinician), head of the clinic, who also treats patients
- Sam (dev-sam) and Priya (dev-priya), clinicians
- Patient Margaret (dev-margaret): Lee is her main clinician, and Priya is on her care team with view-only
  access. Her plan is from frontend/src/mocks/today.js, with a fictional emergency contact. Her exercises
  have "carried_over" baselines so she can try them at home; delete her sit_to_stand baseline to try
  recording one as Lee.
- Patient Walter (dev-walter): Sam's. Lee sees him as head of the clinic but isn't on his care team, so
  Lee has to join it before changing anything.
- Patient Ruth (dev-ruth): Priya's.
- An open invitation for Jordan (jordan@clinic.example), from Lee, never actually sent
- Referral code DEMO2026 from Lee, unused, to try patient sign-up

Email addresses end in .example, so nothing is ever delivered to them. Safe to run again: it only adds what's
missing. With AUTH_MODE=dev, get tokens with `python -m backend.app.dev_auth token <cognito_sub>`.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from .access import main_clinician_id, membership, set_main_clinician
from .config import Settings
from .db import make_engine, make_sessionmaker
from .models import (Baseline, CareTeamMember, Clinic, ClinicianInvite, ClinicMember, ExerciseResult, Patient, PlanItem,
                     ReferralCode, User, new_participant_id)

MARGARET_SUB = "dev-margaret"
CLINICIAN_SUB = "dev-clinician"
SAM_SUB = "dev-sam"
PRIYA_SUB = "dev-priya"
WALTER_SUB = "dev-walter"
RUTH_SUB = "dev-ruth"
DEMO_CODE = "DEMO2026"
DEMO_CLINIC = "Maple Street Physio (demo)"
INVITE_EMAIL = "jordan@clinic.example"
MARGARET_PLAN = [
    {"exercise_id": "arm_abduction", "target_reps": 10, "sets": 2, "rest_seconds": 30, "body_position": "standing",
     "minutes": 3},
    {"exercise_id": "sit_to_stand", "target_reps": 10, "minutes": 3},
    {"exercise_id": "side_leg_raise", "target_reps": 10, "body_position": "standing_with_support", "minutes": 2},
]
SHORT_PLAN = MARGARET_PLAN[:2]  # Walter's and Ruth's: arm raises and sit to stand


def _plan(db, patient, items):
    for position, item in enumerate(items):
        db.add(PlanItem(patient_id=patient.id, position=position, **item))
        db.add(Baseline(patient_id=patient.id, exercise_id=item["exercise_id"], method="carried_over",
                        note="Dev data: introduced before the app"))


def _clinician(db, sub, first_name, clinic, role):
    """The clinician with this sub, made and put in `clinic` if missing."""
    user = db.scalar(select(User).where(User.cognito_sub == sub))
    if user is None:
        user = User(role="clinician", first_name=first_name, cognito_sub=sub,
                    alert_email=f"{first_name.lower()}@clinic.example")
        db.add(user)
        db.flush()
    if membership(db, user) is None:
        db.add(ClinicMember(clinic_id=clinic.id, user_id=user.id, role=role))
        db.flush()
    return user


def _patient(db, sub, first_name, birth_year, plan):
    user = db.scalar(select(User).where(User.cognito_sub == sub))
    if user is None:
        user = User(role="patient", first_name=first_name, cognito_sub=sub, participant_id=new_participant_id())
        db.add(user)
        db.flush()
        _plan(db, user, plan)
        db.add(Patient(user_id=user.id, birth_year=birth_year))
        db.flush()
    return user


def _care_team(db, patient, main, *others):
    """Give the patient this care team if they have none yet: main (full access), then (clinician, access)."""
    details = db.get(Patient, patient.id)
    if main_clinician_id(db, patient.id) is None:
        set_main_clinician(db, details, details.clinician_id or main.id)
    for clinician, access in others:
        if db.get(CareTeamMember, (patient.id, clinician.id)) is None:
            db.add(CareTeamMember(patient_id=patient.id, clinician_id=clinician.id, access=access))
    db.flush()


def seed(db):
    """Returns Margaret's user row, creating the dev data that's missing."""
    margaret = db.scalar(select(User).where(User.role == "patient", User.first_name == "Margaret"))
    if margaret is None:
        margaret = User(role="patient", first_name="Margaret", participant_id=new_participant_id())
        db.add(margaret)
        db.flush()
        _plan(db, margaret, MARGARET_PLAN)
    if margaret.cognito_sub is None:  # seeded before step 3
        margaret.cognito_sub = MARGARET_SUB

    # Lee may already be in a clinic (an earlier seed, or migration 0018's "Lee's clinic"): that one is the demo.
    lee = db.scalar(select(User).where(User.cognito_sub == CLINICIAN_SUB))
    existing = membership(db, lee) if lee is not None else None
    if existing is not None:
        clinic = db.get(Clinic, existing.clinic_id)
    else:
        clinic = Clinic(name=DEMO_CLINIC)
        db.add(clinic)
        db.flush()
    lee = _clinician(db, CLINICIAN_SUB, "Lee", clinic, "head")
    sam = _clinician(db, SAM_SUB, "Sam", clinic, "clinician")
    priya = _clinician(db, PRIYA_SUB, "Priya", clinic, "clinician")

    # Margaret seeded before migration 0002 already has a backfilled row with no clinician: fill it in.
    details = db.get(Patient, margaret.id)
    if details is None:
        details = Patient(birth_year=1948, user_id=margaret.id)
        db.add(details)
    if details.emergency_contact_name is None:
        details.emergency_contact_name = "Daniel"
        details.emergency_contact_phone = "416-555-0142"  # 555-01xx: reserved fictional numbers
        details.emergency_contact_relationship = "Son"
    if details.emergency_contact_email is None:  # also for a Daniel seeded before contacts had an email
        details.emergency_contact_email = "daniel@example.com"
        details.notify_contact_when_unwell = True
    db.flush()
    _care_team(db, margaret, lee, (priya, "view"))
    _care_team(db, _patient(db, WALTER_SUB, "Walter", 1944, SHORT_PLAN), sam)
    _care_team(db, _patient(db, RUTH_SUB, "Ruth", 1951, SHORT_PLAN), priya)

    if db.scalar(select(ClinicianInvite.id).where(ClinicianInvite.email == INVITE_EMAIL)) is None:
        at = datetime.now(timezone.utc)
        db.add(ClinicianInvite(clinic_id=clinic.id, first_name="Jordan", email=INVITE_EMAIL, role="clinician",
                               invited_by=lee.id, created_at=at, expires_at=at + timedelta(days=7),
                               delivery="not_sent", sends=0))
    if db.get(ReferralCode, DEMO_CODE) is None:
        db.add(ReferralCode(code=DEMO_CODE, clinician_id=lee.id, clinic_id=clinic.id,
                            expires_at=datetime.now(timezone.utc) + timedelta(days=365)))
    db.commit()
    return margaret


# Fictional patients for a real clinic (seed-demo): name, birth year, plan, and which of the last 14 days they
# exercised (0 = today). Reps per day ramp up a little; Ruth finds sit to stand hard on her bad days.
DEMO_PATIENTS = [
    ("Margaret", 1948, MARGARET_PLAN, range(1, 14)),
    ("Walter", 1944, SHORT_PLAN, (1, 2, 5, 6, 9, 12, 13)),
    ("Ruth", 1951, SHORT_PLAN, (1, 2, 3, 4, 6, 7, 8, 10, 11)),
]


def _demo_results(db, patient, days, now):
    items = db.scalars(select(PlanItem).where(PlanItem.patient_id == patient.id).order_by(PlanItem.position)).all()
    from .patient_api import prescription_snapshot
    for day in days:
        start = (now - timedelta(days=day)).replace(hour=15, minute=0, second=0, microsecond=0)  # ~10:00 Toronto
        for item in items:
            reps = max(4, item.target_reps - 1 - day // 4)
            hard = patient.first_name == "Ruth" and item.exercise_id == "sit_to_stand" and day % 3 == 0
            sets = item.sets or 1
            db.add(ExerciseResult(
                patient_id=patient.id, plan_item_id=item.id, exercise_id=item.exercise_id, kind="reps", mode="manual",
                target=prescription_snapshot(item), sides=[{"side": None, "reps": reps * sets, "seconds": 40 * sets}],
                stopped_early=hard, feeling="hard" if hard else ("just_right" if day % 2 else "easy"),
                started_at=start, ended_at=start + timedelta(seconds=40 * sets), created_at=start + timedelta(minutes=1)))
            start += timedelta(minutes=item.minutes or 2)


def seed_demo(db, clinic_id, now=None):
    """Fictional patients, plans and two weeks of results under this clinic's head, who must have signed in.

    The patients have made-up Cognito subs ("demo-..."), so nobody can sign in as them; real clinicians and
    patients are still added through the app. Safe to run again: a patient already there is skipped."""
    from uuid import UUID
    now = now or datetime.now(timezone.utc)
    try:
        clinic = db.get(Clinic, UUID(str(clinic_id)))
    except ValueError:
        clinic = None
    if clinic is None:
        raise SystemExit("No clinic with that clinicId (see list-clinics).")
    head = db.scalar(select(User).join(ClinicMember, ClinicMember.user_id == User.id)
                     .where(ClinicMember.clinic_id == clinic.id, ClinicMember.role == "head"))
    if head is None:
        raise SystemExit("The clinic's head hasn't accepted their invitation yet: sign in as them first.")
    added = []
    for first_name, birth_year, plan, days in DEMO_PATIENTS:
        sub = f"demo-{first_name.lower()}-{clinic.id.hex[:12]}"
        if db.scalar(select(User.id).where(User.cognito_sub == sub)) is not None:
            continue
        patient = _patient(db, sub, first_name, birth_year, plan)
        details = db.get(Patient, patient.id)
        details.emergency_contact_name, details.emergency_contact_phone = "Daniel", "416-555-0142"  # fictional
        details.emergency_contact_relationship = "Son"
        _care_team(db, patient, head)
        _demo_results(db, patient, days, now)
        added.append(first_name)
    db.commit()
    return head, added


def main():
    with make_sessionmaker(make_engine(Settings.from_env().database_url))() as db:
        margaret = seed(db)
        print(f"Margaret: user {margaret.id}, cognito_sub {margaret.cognito_sub}, "
              f"participant_id {margaret.participant_id}")
        print(f"Clinic {DEMO_CLINIC}: Lee (head, {CLINICIAN_SUB}), Sam ({SAM_SUB}), Priya ({PRIYA_SUB}). "
              f"Patients Walter ({WALTER_SUB}) and Ruth ({RUTH_SUB}). Referral code: {DEMO_CODE}")


if __name__ == "__main__":
    main()
