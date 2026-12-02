"""Each exercise over time, week by week (GET /api/patients/{id}/exercise-trends)."""

from datetime import date, datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import exercises, models
from backend.app.core import clock as app_clock
from .conftest import assign, make_clinician

pytestmark = pytest.mark.usefixtures("hold_exercise")  # balance_hold: see conftest

NOW = datetime(2026, 11, 25, 15, 0, tzinfo=timezone.utc)  # Wednesday 25 November, 10:00 in Toronto
THIS_WEEK = date(2026, 11, 23)  # its Monday

ARM_RAISE = {"id": "arm_raise", "name": "Arm raises", "bodyArea": "upper", "kind": "reps", "sides": "each",
             "positions": ["seated"], "loads": True, "defaultTarget": {"reps": 10}, "instructions": "Lift.",
             "camera": None}


@pytest.fixture(autouse=True)
def arm_raise(monkeypatch):
    monkeypatch.setitem(exercises.EXERCISES, "arm_raise", ARM_RAISE)


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)


@pytest.fixture
def ada(db, clinician):
    user = models.User(role="patient", first_name="Ada", cognito_sub="sub-ada-t", participant_id=f"p{uuid.uuid4().hex[:16]}")
    db.add(user)
    db.flush()
    db.add(models.Patient(user_id=user.id, clinician_id=clinician.id))
    db.flush()
    assign(db, user.id, clinician.id)
    db.add_all([models.PlanItem(patient_id=user.id, exercise_id="balance_hold", position=0, target_seconds=10,
                                minutes=2, start_date=THIS_WEEK - timedelta(weeks=4)),
                models.PlanItem(patient_id=user.id, exercise_id="sit_to_stand", position=1, target_reps=10, minutes=2,
                                sets=2, start_date=THIS_WEEK - timedelta(weeks=4))])
    db.commit()
    return user


def saved(db, user, exercise_id, when, *, sets=None, sides=None, target=None, kind="reps"):
    db.add(models.ExerciseResult(patient_id=user.id, exercise_id=exercise_id, kind=kind, mode="manual", sets=sets,
                                 sides=sides or [], target=target, created_at=when))
    db.commit()


def at(day, hour=15):
    return datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)


def trends(client, user, weeks=3):
    response = client.get(f"/api/patients/{user.id}/exercise-trends?weeks={weeks}")
    assert response.status_code == 200, response.text
    return response.json()


def test_every_week_is_listed_and_gaps_stay_gaps(clinician_client, ada, clock):
    body = trends(clinician_client, ada)
    assert (body["from"], body["to"], body["weeks"]) == ("2026-11-09", "2026-11-25", 3)
    assert [e["exerciseId"] for e in body["exercises"]] == ["balance_hold", "sit_to_stand"]  # plan order
    stand = body["exercises"][1]
    assert (stand["unit"], stand["perSide"]) == ("reps", False)
    assert stand["weeks"] == [{"weekStart": day, "sessions": 0, "sets": 0, "total": 0, "perSet": None, "bestSet": None,
                              "sides": None, "loadKg": None} for day in ("2026-11-09", "2026-11-16", "2026-11-23")]


def test_sets_sides_best_set_and_older_results(clinician_client, ada, db, clock):
    last_week = THIS_WEEK - timedelta(weeks=1)
    # Set by set: 10 then 8.
    saved(db, ada, "sit_to_stand", at(last_week), sets=[{"set": 1, "sides": [{"side": None, "reps": 10, "seconds": 0}]},
                                                     {"set": 2, "sides": [{"side": None, "reps": 8, "seconds": 0}]}],
          sides=[{"side": None, "reps": 18, "seconds": 0}])
    # Saved before set by set: one set of 12.
    saved(db, ada, "sit_to_stand", at(last_week + timedelta(days=2)), sides=[{"side": None, "reps": 12, "seconds": 0}])
    # A hold on each side, this week.
    saved(db, ada, "balance_hold", at(THIS_WEEK), kind="hold",
          sets=[{"set": 1, "sides": [{"side": "left", "reps": 0, "seconds": 10}, {"side": "right", "reps": 0, "seconds": 7.5}]}],
          sides=[{"side": "left", "reps": 0, "seconds": 10}, {"side": "right", "reps": 0, "seconds": 7.5}])
    body = trends(clinician_client, ada)
    leg, stand = body["exercises"]
    assert stand["weeks"][1] == {"weekStart": "2026-11-16", "sessions": 2, "sets": 3, "total": 30, "perSet": 10.0,
                                "bestSet": 12, "sides": None, "loadKg": None}
    assert (leg["unit"], leg["perSide"]) == ("seconds", True)
    assert leg["weeks"][2] | {"sides": {"left": 10, "right": 7.5}, "bestSet": 10, "total": 17.5, "perSet": 17.5} == leg["weeks"][2]


def test_load_in_kg_and_exercises_outside_the_plan(clinician_client, ada, db, clock):
    for day, kg in ((THIS_WEEK, 1), (THIS_WEEK + timedelta(days=1), 1.5)):
        saved(db, ada, "arm_raise", at(day), sets=[{"set": 1, "sides": [{"side": "left", "reps": 8, "seconds": 0}]}],
              sides=[{"side": "left", "reps": 8, "seconds": 0}],
              target={"reps": 8, "sets": 1, "side": "left", "load": {"description": "Weight", "kg": kg}})
    saved(db, ada, "arm_raise", at(THIS_WEEK - timedelta(weeks=1)),
          sides=[{"side": "left", "reps": 8, "seconds": 0}], target={"reps": 8, "load": {"description": "Red band"}})
    body = trends(clinician_client, ada)
    arm = body["exercises"][2]  # not in the plan: after it
    assert arm["exerciseId"] == "arm_raise"
    assert arm["weeks"][2]["loadKg"] == 1.5 and arm["weeks"][2]["sides"] == {"left": 16}
    assert arm["weeks"][1]["loadKg"] is None  # a band, no kg


def test_weeks_follow_the_patients_time_zone(clinician_client, ada, db, clock):
    # Monday 23 November 02:00 UTC is still Sunday evening in Toronto: last week.
    saved(db, ada, "sit_to_stand", datetime(2026, 11, 23, 2, 0, tzinfo=timezone.utc),
          sides=[{"side": None, "reps": 5, "seconds": 0}])
    stand = trends(clinician_client, ada)["exercises"][1]
    assert [w["sessions"] for w in stand["weeks"]] == [0, 1, 0]


def test_own_patients_only_and_audited(app, clinician_client, ada, db, bearer, clock):
    trends(clinician_client, ada)
    assert db.scalar(select(models.AuditEvent.action).order_by(models.AuditEvent.id.desc())) == "trends.viewed"
    other = make_clinician(db, "Kim", "sub-kim")
    db.add(other)
    db.commit()
    assert TestClient(app, headers=bearer("sub-kim")).get(f"/api/patients/{ada.id}/exercise-trends").status_code == 404
    patient = TestClient(app, headers=bearer(ada.cognito_sub))
    assert patient.get(f"/api/patients/{ada.id}/exercise-trends").status_code == 403
    assert clinician_client.get(f"/api/patients/{ada.id}/exercise-trends?weeks=0").status_code == 422
    assert clinician_client.get(f"/api/patients/{ada.id}/exercise-trends?weeks=53").status_code == 422
