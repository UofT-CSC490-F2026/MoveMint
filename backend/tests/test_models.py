import re
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from data_pipeline.adapters.frontend import ID_PATTERN
from backend.app.models import Clinic, ExerciseResult, PlanItem, ReferralCode, UnwellReport, User, new_participant_id
from backend.app.seed import MARGARET_PLAN, seed

pytestmark = pytest.mark.usefixtures("hold_exercise")  # balance_hold: see conftest


def patient(name="Ada", **extra):
    return User(role="patient", first_name=name, participant_id=new_participant_id(), **extra)


def test_participant_ids_are_random_and_pipeline_safe():
    ids = {new_participant_id() for _ in range(1000)}
    assert len(ids) == 1000
    assert all(ID_PATTERN.fullmatch(pid) for pid in ids)


def test_participant_id_is_not_the_user_id_or_email(db):
    user = patient()
    db.add(user)
    db.commit()
    assert user.participant_id != str(user.id)
    assert "@" not in user.participant_id
    assert re.fullmatch(r"p[0-9a-f]{16}", user.participant_id)


def test_participant_id_is_unique(db):
    first = patient()
    db.add(first)
    db.commit()
    db.add(User(role="patient", first_name="Copy", participant_id=first.participant_id))
    with pytest.raises(IntegrityError):
        db.commit()


@pytest.mark.parametrize("user", [
    User(role="patient", first_name="NoId"),                                   # patient without participant_id
    User(role="clinician", first_name="Dr", participant_id="p0000000000000000"),  # clinician with one
    User(role="admin", first_name="X"),                                        # unknown role
], ids=["patient-without-id", "clinician-with-id", "bad-role"])
def test_user_constraints(db, user):
    db.add(user)
    with pytest.raises(IntegrityError):
        db.commit()


@pytest.mark.parametrize("targets", [{}, {"target_reps": 10, "target_seconds": 10}], ids=["none", "both"])
def test_plan_item_needs_exactly_one_target(db, targets):
    user = patient()
    db.add(user)
    db.flush()
    db.add(PlanItem(patient_id=user.id, exercise_id="arm_abduction", position=0, minutes=2, **targets))
    with pytest.raises(IntegrityError):
        db.commit()


def test_result_report_and_referral_rows(db):
    user, clinician, clinic = patient(), User(role="clinician", first_name="Dr"), Clinic(name="Clinic")
    db.add_all([user, clinician, clinic])
    db.flush()
    item = PlanItem(patient_id=user.id, exercise_id="balance_hold", position=0, target_seconds=10, minutes=2)
    db.add(item)
    db.flush()
    sides = [{"side": "left", "reps": 0, "seconds": 10}, {"side": "right", "reps": 0, "seconds": 9}]
    db.add_all([
        ExerciseResult(patient_id=user.id, plan_item_id=item.id, exercise_id="balance_hold", kind="hold",
                       mode="manual", target={"seconds": 10}, sides=sides, stopped_early=False,
                       feeling="just_right", started_at=datetime.now(timezone.utc), ended_at=datetime.now(timezone.utc)),
        UnwellReport(patient_id=user.id, plan_item_id=item.id, exercise_id="balance_hold", details={"sides": sides}),
        ReferralCode(code="ABCD1234", clinician_id=clinician.id, clinic_id=clinic.id, expires_at=datetime.now(timezone.utc) + timedelta(days=7)),
    ])
    db.commit()
    result = db.scalar(select(ExerciseResult))
    assert result.sides == sides and result.created_at is not None
    assert item.start_date == date.today()


def test_result_feeling_must_be_known(db):
    user = patient()
    db.add(user)
    db.flush()
    db.add(ExerciseResult(patient_id=user.id, exercise_id="arm_abduction", kind="reps", mode="manual",
                          sides=[{"side": None, "reps": 10, "seconds": 0}], feeling="great"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_seed_creates_margaret_once(db):
    margaret = seed(db)
    again = seed(db)
    assert again.id == margaret.id
    items = db.scalars(select(PlanItem).where(PlanItem.patient_id == margaret.id).order_by(PlanItem.position)).all()
    assert [i.exercise_id for i in items] == [p["exercise_id"] for p in MARGARET_PLAN]
    assert all(i.target_reps == 10 and i.target_seconds is None for i in items)
