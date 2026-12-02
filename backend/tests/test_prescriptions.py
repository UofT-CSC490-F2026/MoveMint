"""Fuller prescriptions: sets, side, position, load, rest and days of the week on each plan item;
results set by set with a snapshot of what was prescribed; which set and side a recording is."""

from datetime import date, datetime, timedelta, timezone
import json
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from data_pipeline.tests.frontend_fixtures import session_payload
from backend.app import exercises, models
from backend.app.core import clock as app_clock

from .conftest import introduce, assign

pytestmark = pytest.mark.usefixtures("hold_exercise")  # balance_hold: see conftest

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)  # Monday 23 November, 10:00 in Toronto
TODAY = date(2026, 11, 23)

# An exercise that allows everything, for these tests only (like arm_abduction, kept apart from the registry).
ARM_RAISE = {"id": "arm_raise", "name": "Arm raises", "bodyArea": "upper", "kind": "reps", "sides": "each",
             "positions": ["seated", "standing_with_support", "standing"], "loads": True,
             "defaultTarget": {"reps": 10}, "instructions": "Lift your arm.", "camera": None}


@pytest.fixture(autouse=True)
def arm_raise(monkeypatch):
    monkeypatch.setitem(exercises.EXERCISES, "arm_raise", ARM_RAISE)


@pytest.fixture
def clock(monkeypatch):
    state = {"now": NOW}
    monkeypatch.setattr(app_clock, "utcnow", lambda: state["now"])
    return state


@pytest.fixture
def ada(db, clinician):
    user = models.User(role="patient", first_name="Ada", cognito_sub="sub-ada-p", participant_id=f"p{uuid.uuid4().hex[:16]}")
    db.add(user)
    db.flush()
    db.add(models.Patient(user_id=user.id, clinician_id=clinician.id))
    db.flush()
    assign(db, user.id, clinician.id)
    db.commit()
    introduce(db, user, "arm_raise", "arm_abduction", "balance_hold", "sit_to_stand")
    return user


@pytest.fixture
def ada_client(app, ada, bearer):
    return TestClient(app, headers=bearer(ada.cognito_sub))


FULL = {"exerciseId": "arm_raise", "target": {"reps": 8}, "minutes": 6, "sets": 2, "side": "left",
        "position": "seated", "load": {"description": "  Red   band "}, "restSeconds": 45,
        "daysOfWeek": ["fri", "mon", "wed"]}


def put_plan(client, user, *items, start=None):
    body = {"items": list(items), **({"startDate": start} if start else {})}
    return client.put(f"/api/patients/{user.id}/plan", json=body)


def rows(db, user):
    return list(db.scalars(select(models.PlanItem).where(models.PlanItem.patient_id == user.id)
                           .order_by(models.PlanItem.start_date, models.PlanItem.position)))


# --------------------------------------------------------------------------------------------------- plan

def test_the_full_prescription_is_saved_shown_and_kept_in_history(clinician_client, ada, ada_client, db, clock):
    saved = put_plan(clinician_client, ada, FULL)
    assert saved.status_code == 200, saved.text
    prescription = {"target": {"reps": 8}, "sets": 2, "side": "left", "position": "seated",
                    "load": {"description": "Red band"}, "restSeconds": 45, "daysOfWeek": ["mon", "wed", "fri"]}
    assert saved.json()["items"][0] | prescription == saved.json()["items"][0]
    assert saved.json()["items"][0]["order"] == 0
    detail = clinician_client.get(f"/api/patients/{ada.id}").json()
    assert detail["plan"]["current"][0] | prescription == detail["plan"]["current"][0]
    history = clinician_client.get(f"/api/patients/{ada.id}/plan/history").json()
    assert history[0]["items"] == [{"exerciseId": "arm_raise", "minutes": 6, **prescription}]
    today = ada_client.get("/api/today").json()["plan"]  # a Monday
    assert today[0] == {"id": rows(db, ada)[0].id, "exerciseId": "arm_raise", "minutes": 6, "status": "next",
                        **prescription}
    row = rows(db, ada)[0]
    assert (row.sets, row.side, row.body_position, row.load, row.rest_seconds, row.days_of_week) == (
        2, "left", "seated", {"description": "Red band"}, 45, ["mon", "wed", "fri"])


def test_defaults_mean_what_plans_meant_before(clinician_client, ada, clock):
    saved = put_plan(clinician_client, ada, {"exerciseId": "arm_abduction", "target": {"reps": 10}, "minutes": 2})
    assert {key: saved.json()["items"][0][key] for key in ("sets", "side", "position", "load", "restSeconds",
                                                           "daysOfWeek")} == {
        "sets": 1, "side": None, "position": None, "load": None, "restSeconds": None, "daysOfWeek": None}


def test_tidied_on_the_way_in(clinician_client, ada, clock):
    every_day = {**FULL, "daysOfWeek": ["sun", "sat", "fri", "thu", "wed", "tue", "mon"]}
    one_set = {**FULL, "exerciseId": "arm_raise", "side": "right", "sets": 1, "restSeconds": 60}
    items = put_plan(clinician_client, ada, every_day, one_set).json()["items"]
    assert items[0]["daysOfWeek"] is None  # all seven = every day
    assert items[1]["restSeconds"] is None  # one set: nothing to rest between
    weighed = {**FULL, "load": {"description": "Water bottle", "kg": 0.5}}
    assert put_plan(clinician_client, ada, weighed).json()["items"][0]["load"] == {"description": "Water bottle", "kg": 0.5}


@pytest.mark.parametrize("change", [
    {"exerciseId": "sit_to_stand", "side": "left", "load": None, "position": None},  # sit to stand has no side
    {"side": "both"},
    {"position": "lying"},
    {"exerciseId": "balance_hold", "target": {"seconds": 10}, "side": None, "load": None, "position": "seated"},
    {"exerciseId": "sit_to_stand", "side": None, "load": None, "position": "standing"},  # its own position
    {"exerciseId": "sit_to_stand", "side": None, "position": None},  # sit to stand takes no load
    {"sets": 0}, {"sets": 6},
    {"restSeconds": -1}, {"restSeconds": 301},
    {"daysOfWeek": []}, {"daysOfWeek": ["mon", "mon"]}, {"daysOfWeek": ["funday"]},
    {"load": {"description": "   "}}, {"load": {"description": "x" * 61}}, {"load": {"description": "Band", "kg": 0}},
    {"load": {"description": "Band", "kg": 51}},
], ids=lambda change: ",".join(f"{k}={v}" for k, v in change.items())[:60])
def test_only_what_the_exercise_allows(clinician_client, ada, clock, change):
    response = put_plan(clinician_client, ada, {**FULL, **change})
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "invalid_request"


def test_changing_only_the_prescription_today_keeps_todays_result(clinician_client, ada, ada_client, db, clock):
    put_plan(clinician_client, ada, FULL)
    item_id = rows(db, ada)[0].id
    assert ada_client.post("/api/results", json={"planItemId": item_id, "exerciseId": "arm_raise", "kind": "reps",
                                                 "mode": "manual", "sides": [{"side": "left", "reps": 16}]}).status_code == 201
    put_plan(clinician_client, ada, {**FULL, "sets": 3, "load": {"description": "Green band"}})
    assert [row.id for row in rows(db, ada)] == [item_id]  # same item, updated
    assert rows(db, ada)[0].sets == 3
    assert ada_client.get("/api/today").json()["plan"][0]["status"] == "done"
    # The result keeps the prescription it was done against.
    result = db.scalar(select(models.ExerciseResult))
    assert result.target["sets"] == 2 and result.target["load"] == {"description": "Red band"}


def test_the_same_prescription_keeps_its_item_from_a_later_date(clinician_client, ada, db, clock):
    put_plan(clinician_client, ada, FULL)
    put_plan(clinician_client, ada, FULL, start=(TODAY + timedelta(days=3)).isoformat())
    assert len(rows(db, ada)) == 1
    put_plan(clinician_client, ada, {**FULL, "sets": 3}, start=(TODAY + timedelta(days=3)).isoformat())
    assert [(r.sets, r.start_date, r.end_date) for r in rows(db, ada)] == [
        (2, TODAY, TODAY + timedelta(days=2)), (3, TODAY + timedelta(days=3), None)]


# ------------------------------------------------------------------------------------ days of the week

def test_today_lists_only_whats_scheduled_and_plan_index_follows_it(clinician_client, ada, ada_client, db, clock):
    put_plan(clinician_client, ada,
             {"exerciseId": "arm_abduction", "target": {"reps": 10}, "minutes": 2, "daysOfWeek": ["tue", "thu"]},
             {"exerciseId": "sit_to_stand", "target": {"reps": 10}, "minutes": 3})
    today = ada_client.get("/api/today").json()["plan"]  # Monday: no arm raises
    assert [item["exerciseId"] for item in today] == ["sit_to_stand"]
    # planIndex 0 is today's first exercise, as Today shows it: sit to stand, not arm raises.
    saved = ada_client.post("/api/results", json={"planIndex": 0, "exerciseId": "sit_to_stand", "kind": "reps",
                                                  "mode": "manual", "sides": [{"reps": 10}]})
    assert saved.status_code == 201, saved.text
    clock["now"] = NOW + timedelta(days=1)  # Tuesday
    assert [item["exerciseId"] for item in ada_client.get("/api/today").json()["plan"]] == ["arm_abduction", "sit_to_stand"]


def test_adherence_counts_only_scheduled_days(clinician_client, ada, ada_client, db, clock):
    start = TODAY - timedelta(days=6)  # Tuesday 17th
    db.add(models.PlanItem(patient_id=ada.id, exercise_id="arm_abduction", position=0, target_reps=10, minutes=2,
                           days_of_week=["mon", "wed", "fri"], start_date=start))
    db.commit()
    item = rows(db, ada)[0]
    for day, hour in ((TODAY - timedelta(days=5), 15), (TODAY - timedelta(days=4), 15)):  # Wed (planned), Thu (not)
        db.add(models.ExerciseResult(patient_id=ada.id, plan_item_id=item.id, exercise_id="arm_abduction", kind="reps",
                                     mode="manual", sides=[{"side": None, "reps": 10, "seconds": 0}],
                                     created_at=datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)))
    db.commit()
    progress = ada_client.get("/api/me/progress?days=7").json()
    planned = {row["date"]: row["planned"] for row in progress["days"]}
    assert planned == {"2026-11-17": 0, "2026-11-18": 1, "2026-11-19": 0, "2026-11-20": 1, "2026-11-21": 0,
                       "2026-11-22": 0, "2026-11-23": 1}
    assert progress["totals"]["planned"] == 3 and progress["totals"]["done"] == 1
    assert [row["extra"] for row in progress["days"]][2] == 1  # done on Thursday: on top of the plan
    # The patient list counts the same days.
    listed = clinician_client.get("/api/patients").json()["patients"][0]
    assert listed["last7Days"]["planned"] == 3 and listed["last7Days"]["done"] == 1


# ------------------------------------------------------------------------------------------------ results

def test_results_set_by_set(clinician_client, ada, ada_client, db, clock):
    put_plan(clinician_client, ada, FULL)
    body = {"planIndex": 0, "exerciseId": "arm_raise", "kind": "reps", "mode": "manual", "stoppedEarly": True,
            "sets": [{"set": 1, "sides": [{"side": "left", "reps": 8}]},
                     {"set": 2, "sides": [{"side": "left", "reps": 5}]}]}
    response = ada_client.post("/api/results", json=body)
    assert response.status_code == 201, response.text
    result = response.json()["plan"][0]["result"]
    assert result["sides"] == [{"side": "left", "reps": 13, "seconds": 0}]  # totals, for older screens
    assert result["sets"] == [{"set": 1, "sides": [{"side": "left", "reps": 8, "seconds": 0}]},
                              {"set": 2, "sides": [{"side": "left", "reps": 5, "seconds": 0}]}]
    assert result["target"] == {"reps": 8, "sets": 2, "side": "left", "position": "seated",
                                "load": {"description": "Red band"}, "restSeconds": 45,
                                "daysOfWeek": ["mon", "wed", "fri"]}
    progress = ada_client.get("/api/me/progress?days=1").json()
    assert progress["byExercise"][0]["totalReps"] == 13


def test_both_sides_over_sets_add_up_per_side(clinician_client, ada, ada_client, clock):
    put_plan(clinician_client, ada, {**FULL, "side": None})
    body = {"planIndex": 0, "exerciseId": "arm_raise", "kind": "reps", "mode": "manual",
            "sets": [{"set": 1, "sides": [{"side": "left", "reps": 8}, {"side": "right", "reps": 7}]},
                     {"set": 2, "sides": [{"side": "left", "reps": 8}, {"side": "right", "reps": 8}]}]}
    result = ada_client.post("/api/results", json=body).json()["plan"][0]["result"]
    assert result["sides"] == [{"side": "left", "reps": 16, "seconds": 0}, {"side": "right", "reps": 15, "seconds": 0}]


@pytest.mark.parametrize("change", [
    {"sets": None, "sides": None},
    {"sets": [{"set": 2, "sides": [{"reps": 8}]}]},
    {"sets": [{"set": 1, "sides": [{"reps": 8}]}, {"set": 1, "sides": [{"reps": 8}]}]},
    {"sets": [{"set": 1, "sides": []}]},
], ids=["nothing", "starts-at-2", "repeated", "no-sides"])
def test_sets_must_make_sense(clinician_client, ada, ada_client, clock, change):
    put_plan(clinician_client, ada, FULL)
    body = {"planIndex": 0, "exerciseId": "arm_raise", "kind": "reps", "mode": "manual", **change}
    assert ada_client.post("/api/results", json=body).status_code == 422


# ------------------------------------------------------------------------------------- camera recordings

def upload(client, payload):
    return client.post("/api/sessions", content=json.dumps(payload), headers={"Content-Type": "application/json"})


def test_a_recording_says_which_set_and_side(patient_client, patient, db):
    introduce(db, patient, "sit_to_stand")
    payload = {**session_payload(n_reps=3, session_id="sess-set-2"), "set_index": 2, "side": None}
    assert upload(patient_client, payload).status_code == 200
    row = db.scalar(select(models.Session).where(models.Session.session_id == "sess-set-2"))
    assert (row.set_index, row.side) == (2, None)
    plain = session_payload(n_reps=3, session_id="sess-plain")  # older apps don't say: still fine
    assert upload(patient_client, plain).status_code == 200
    assert db.scalar(select(models.Session.set_index).where(models.Session.session_id == "sess-plain")) is None


@pytest.mark.parametrize("extra", [{"set_index": 0}, {"set_index": 6}, {"set_index": "2"}, {"set_index": True},
                                   {"side": "both"}])
def test_a_bad_set_or_side_is_refused_before_processing(patient_client, patient, db, extra):
    introduce(db, patient, "sit_to_stand")
    response = upload(patient_client, {**session_payload(n_reps=3, session_id="sess-bad"), **extra})
    assert response.status_code == 422
    assert db.scalar(select(models.Session)) is None
