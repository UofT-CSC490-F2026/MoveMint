from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.core import clock as app_clock

from .conftest import introduce, clinic_of

pytestmark = pytest.mark.usefixtures("hold_exercise")  # balance_hold: see conftest

# 10:00 in Toronto on Monday 23 November 2026.
NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
TODAY = date(2026, 11, 23)


@pytest.fixture
def clock(monkeypatch):
    state = {"now": NOW}
    monkeypatch.setattr(app_clock, "utcnow", lambda: state["now"])
    return state


@pytest.fixture
def plan(db, patient):
    items = [models.PlanItem(patient_id=patient.id, exercise_id="arm_abduction", position=0, target_reps=10, minutes=2,
                             start_date=TODAY - timedelta(days=7)),
             models.PlanItem(patient_id=patient.id, exercise_id="sit_to_stand", position=1, target_reps=10, minutes=3,
                             start_date=TODAY - timedelta(days=7)),
             models.PlanItem(patient_id=patient.id, exercise_id="balance_hold", position=2, target_seconds=10,
                             minutes=2, start_date=TODAY - timedelta(days=7))]
    db.add_all(items)
    db.commit()
    introduce(db, patient, "arm_abduction", "sit_to_stand", "balance_hold")
    return items


def result(exercise="arm_abduction", **extra):
    body = {"exerciseId": exercise, "kind": "hold" if exercise == "balance_hold" else "reps", "mode": "manual",
            "target": {"reps": 10}, "sides": [{"side": None, "reps": 10, "seconds": 0}], "stoppedEarly": False,
            "startedAt": "2026-11-23T14:55:00Z", "endedAt": "2026-11-23T14:58:00Z", "feeling": "just_right"}
    return {**body, **extra}


def statuses(today):
    return [item["status"] for item in today["plan"]]


# -------------------------------------------------------------------------------------------------- today

def test_rest_day(patient_client, clock):
    today = patient_client.get("/api/today").json()
    assert today == {"date": "2026-11-23", "timezone": "America/Toronto", "patient": {"firstName": "Ada"}, "plan": [],
                     "planChange": None}


def test_today_matches_the_mock_shape(patient_client, plan, clock):
    today = patient_client.get("/api/today").json()
    assert statuses(today) == ["next", "later", "later"]
    assert today["plan"][0] == {"id": plan[0].id, "exerciseId": "arm_abduction", "target": {"reps": 10}, "minutes": 2,
                                "status": "next", "sets": 1, "side": None, "position": None, "load": None,
                                "restSeconds": None, "daysOfWeek": None}
    assert today["plan"][2]["target"] == {"seconds": 10}


def test_only_items_active_today(patient_client, plan, db, patient, clock):
    db.add_all([models.PlanItem(patient_id=patient.id, exercise_id="arm_abduction", position=3, target_reps=5, minutes=1,
                                start_date=TODAY - timedelta(days=30), end_date=TODAY - timedelta(days=1)),
                models.PlanItem(patient_id=patient.id, exercise_id="arm_abduction", position=4, target_reps=5, minutes=1,
                                start_date=TODAY + timedelta(days=1))])
    db.commit()
    assert len(patient_client.get("/api/today").json()["plan"]) == 3


# ------------------------------------------------------------------------------------------------ results

def test_save_by_plan_index_like_the_mock(patient_client, plan, clock, db):
    response = patient_client.post("/api/results", json=result(planIndex=0))
    assert response.status_code == 201, response.text
    today = response.json()
    assert statuses(today) == ["done", "next", "later"]
    saved = today["plan"][0]["result"]
    assert saved["sides"] == [{"side": None, "reps": 10, "seconds": 0}] and saved["feeling"] == "just_right"
    assert saved["savedAt"] == "2026-11-23T15:00:00+00:00"  # ISO 8601, readable by JS Date
    row = db.scalar(select(models.ExerciseResult))
    assert row.plan_item_id == plan[0].id and row.mode == "manual" and row.target == {"reps": 10, "sets": 1}


def test_save_by_plan_item_id_out_of_order(patient_client, plan, clock):
    today = patient_client.post("/api/results", json=result("balance_hold", planItemId=plan[2].id,
                                                            target={"seconds": 10},
                                                            sides=[{"side": "left", "seconds": 10},
                                                                   {"side": "right", "seconds": 9.5}])).json()
    assert statuses(today) == ["next", "later", "done"]


def test_doing_an_exercise_twice_keeps_it_done_with_the_latest(patient_client, plan, clock):
    patient_client.post("/api/results", json=result(planIndex=0, feeling="hard"))
    today = patient_client.post("/api/results", json=result(planIndex=0, feeling="easy")).json()
    assert statuses(today) == ["done", "next", "later"]
    assert today["plan"][0]["result"]["feeling"] == "easy"


def test_extra_exercise_outside_the_plan(patient_client, plan, clock):
    response = patient_client.post("/api/results", json=result("sit_to_stand"))
    assert response.status_code == 201
    assert statuses(response.json()) == ["next", "later", "later"]


@pytest.mark.parametrize("ref, status, code", [
    ({"planIndex": 7}, 400, "unknown_plan_item"),
    ({"planItemId": 999999}, 404, "unknown_plan_item"),
    ({"planIndex": 1}, 400, "wrong_exercise"),
])
def test_bad_plan_references(patient_client, plan, clock, ref, status, code):
    response = patient_client.post("/api/results", json=result(**ref))
    assert response.status_code == status and response.json()["code"] == code


def test_cannot_save_to_another_patients_plan(app, patient_client, plan, db, bearer, clock):
    other = models.User(role="patient", first_name="Bo", cognito_sub="sub-bo", participant_id="pbo0000000000000")
    db.add(other)
    db.commit()
    response = TestClient(app, headers=bearer("sub-bo")).post("/api/results", json=result(planItemId=plan[0].id))
    assert response.status_code == 404


@pytest.mark.parametrize("change", [
    {"sides": []}, {"kind": "walk"}, {"mode": "auto"}, {"feeling": "great"}, {"exerciseId": "Arm Raise!"},
    {"sides": [{"reps": -1}]}, {"sides": [{"side": "middle"}]},
], ids=["no-sides", "walk", "mode", "feeling", "exercise-id", "negative", "side"])
def test_result_validation(patient_client, plan, clock, change):
    response = patient_client.post("/api/results", json=result(**change))
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"


def test_link_to_own_camera_session_only(patient_client, patient, plan, db, clock):
    db.add_all([models.Session(session_id="mine", participant_id=patient.participant_id, exercise_id="sit_to_stand",
                               landed_path="x", summary={}),
                models.Session(session_id="theirs", participant_id="pother", exercise_id="sit_to_stand",
                               landed_path="y", summary={})])
    db.commit()
    ok = patient_client.post("/api/results", json=result("sit_to_stand", planIndex=1, mode="live", sessionId="mine"))
    assert ok.status_code == 201 and ok.json()["plan"][1]["result"]["sessionId"] == "mine"
    bad = patient_client.post("/api/results", json=result("sit_to_stand", planIndex=1, sessionId="theirs"))
    assert bad.status_code == 400 and bad.json()["code"] == "unknown_session"


def test_today_is_the_patients_day_not_the_servers(patient_client, plan, clock):
    clock["now"] = datetime(2026, 11, 24, 3, 0, tzinfo=timezone.utc)  # 22:00 on the 23rd in Toronto
    today = patient_client.post("/api/results", json=result(planIndex=0)).json()
    assert today["date"] == "2026-11-23" and statuses(today) == ["done", "next", "later"]
    clock["now"] = datetime(2026, 11, 24, 6, 0, tzinfo=timezone.utc)  # 01:00 on the 24th: a new day
    today = patient_client.get("/api/today").json()
    assert today["date"] == "2026-11-24" and statuses(today) == ["next", "later", "later"]


def test_another_time_zone(patient_client, patient, plan, db, clock):
    db.get(models.Patient, patient.id) or db.add(models.Patient(user_id=patient.id))
    db.flush()
    # Saskatchewan: UTC-6 all year, so this doesn't depend on daylight-saving rules in the tz database.
    db.get(models.Patient, patient.id).timezone = "America/Regina"
    db.commit()
    clock["now"] = datetime(2026, 11, 24, 5, 0, tzinfo=timezone.utc)  # 23:00 on the 23rd in Regina
    assert patient_client.get("/api/today").json()["date"] == "2026-11-23"


def test_unknown_time_zone_is_refused():
    with pytest.raises(ValueError):
        models.Patient(timezone="Mars/Olympus")


# ------------------------------------------------------------------------------------------------ unwell

def test_unwell_report_is_always_saved(patient_client, plan, db, clock):
    response = patient_client.post("/api/alerts/unwell", json={
        "exerciseId": "balance_hold", "planIndex": 9, "sides": [{"side": "left", "seconds": 4}]})
    assert response.status_code == 201
    body = response.json()
    assert body["alertSent"] is False and body["emergencyContact"] is None
    row = db.scalar(select(models.UnwellReport))
    assert row.exercise_id == "balance_hold" and row.plan_item_id is None
    assert row.details == {"sides": [{"side": "left", "reps": 0, "seconds": 4.0}], "planIndex": 9}


def test_unwell_links_the_plan_item_and_shows_who_to_contact(patient_client, plan, db, clock, clinician, patient):
    db.get(models.Patient, patient.id) or db.add(models.Patient(user_id=patient.id))
    db.flush()
    row = db.get(models.Patient, patient.id)
    row.clinician_id = clinician.id
    db.commit()
    patient_client.put("/api/me/emergency-contact", json={"name": "Daniel", "phone": "416-555-0142"})
    body = patient_client.post("/api/alerts/unwell", json={"planIndex": 2}).json()
    assert body["careTeam"] == {"clinicianFirstName": "Lee"}
    assert body["emergencyContact"]["name"] == "Daniel"
    report = db.scalar(select(models.UnwellReport))
    assert report.plan_item_id == plan[2].id and report.exercise_id == "balance_hold"


def test_unwell_with_nothing_else(patient_client, clock):
    assert patient_client.post("/api/alerts/unwell", json={}).status_code == 201


# ------------------------------------------------------------------------------------- emergency contact

def test_emergency_contact(patient_client):
    assert patient_client.get("/api/me/emergency-contact").json() is None
    saved = patient_client.put("/api/me/emergency-contact",
                               json={"name": "  Daniel ", "phone": "+1 (416) 555-0142", "relationship": "Son"})
    assert saved.status_code == 200
    assert saved.json() == {"name": "Daniel", "phone": "+1 (416) 555-0142", "relationship": "Son", "email": None,
                            "notifyWhenUnwell": False}  # off until the patient agrees
    assert patient_client.get("/api/me/emergency-contact").json()["relationship"] == "Son"
    assert patient_client.delete("/api/me/emergency-contact").json() is None
    assert patient_client.get("/api/me/emergency-contact").json() is None


@pytest.mark.parametrize("body", [{"name": "", "phone": "4165550142"}, {"name": "D", "phone": "12"},
                                  {"name": "D", "phone": "call me"}, {"name": "D"},
                                  {"name": "D", "phone": "4165550142", "email": "not an email"}])
def test_emergency_contact_validation(patient_client, body):
    assert patient_client.put("/api/me/emergency-contact", json=body).status_code == 422


# ---------------------------------------------------------------------------------------------- progress

def test_progress(patient_client, plan, db, patient, clock):
    clock["now"] = datetime(2026, 11, 21, 15, 0, tzinfo=timezone.utc)  # two days ago
    patient_client.post("/api/results", json=result(planIndex=0, feeling="easy"))
    patient_client.post("/api/results", json=result("sit_to_stand", planIndex=1, feeling="hard"))
    clock["now"] = NOW
    patient_client.post("/api/results", json=result(planIndex=0))
    patient_client.post("/api/results", json=result("sit_to_stand"))  # extra, not in the plan
    patient_client.post("/api/alerts/unwell", json={})

    progress = patient_client.get("/api/me/progress", params={"days": 3}).json()
    assert progress["from"] == "2026-11-21" and progress["to"] == "2026-11-23"
    assert progress["days"] == [
        {"date": "2026-11-21", "planned": 3, "done": 2, "extra": 0, "unwell": 0},
        {"date": "2026-11-22", "planned": 3, "done": 0, "extra": 0, "unwell": 0},
        {"date": "2026-11-23", "planned": 3, "done": 1, "extra": 1, "unwell": 1},
    ]
    assert progress["totals"] == {"planned": 9, "done": 3, "adherence": 0.333, "activeDays": 2, "unwellReports": 1}
    arms = next(e for e in progress["byExercise"] if e["exerciseId"] == "arm_abduction")
    assert arms["times"] == 2 and arms["totalReps"] == 20 and arms["feelings"]["easy"] == 1
    assert progress["lastActivityAt"] == "2026-11-23T15:00:00+00:00"


def test_progress_now_vs_when_they_started(patient_client, plan, clock):
    """Each exercise: the most in one set in their first result ever and in their latest."""
    clock["now"] = datetime(2026, 10, 1, 15, 0, tzinfo=timezone.utc)  # long before the 28 days shown
    patient_client.post("/api/results", json=result(sides=[{"side": None, "reps": 6, "seconds": 0}]))
    clock["now"] = NOW
    patient_client.post("/api/results", json=result(sets=[
        {"set": 1, "sides": [{"side": None, "reps": 12, "seconds": 0}]},
        {"set": 2, "sides": [{"side": None, "reps": 10, "seconds": 0}]}], sides=None))
    patient_client.post("/api/results", json=result("balance_hold", sides=[{"side": "left", "reps": 0, "seconds": 9},
                                                                            {"side": "right", "reps": 0, "seconds": 7}]))
    entries = {e["exerciseId"]: e for e in patient_client.get("/api/me/progress").json()["byExercise"]}
    assert entries["arm_abduction"]["firstBest"] == {"value": 6, "unit": "reps", "at": "2026-10-01T15:00:00+00:00"}
    assert entries["arm_abduction"]["latestBest"] == {"value": 12, "unit": "reps", "at": "2026-11-23T15:00:00+00:00"}
    assert entries["arm_abduction"]["times"] == 1  # only the result in the 28 days counts here
    # Only one result: nothing to compare yet.
    assert entries["balance_hold"]["firstBest"] == {"value": 9, "unit": "seconds", "at": "2026-11-23T15:00:00+00:00"}
    assert entries["balance_hold"]["latestBest"] is None


def test_progress_with_no_plan_has_no_adherence(patient_client, clock):
    progress = patient_client.get("/api/me/progress").json()
    assert len(progress["days"]) == 28 and progress["totals"]["adherence"] is None
    assert progress["lastActivityAt"] is None


@pytest.mark.parametrize("days", [0, 366])
def test_progress_range_is_bounded(patient_client, days):
    assert patient_client.get("/api/me/progress", params={"days": days}).status_code == 422


# ----------------------------------------------------------------------------------------------- access

@pytest.mark.parametrize("method, path", [("get", "/api/today"), ("post", "/api/results"),
                                          ("post", "/api/alerts/unwell"), ("get", "/api/me/emergency-contact"),
                                          ("get", "/api/me/progress")])
def test_patients_only(client, clinician_client, method, path):
    assert getattr(client, method)(path).status_code == 401
    assert getattr(clinician_client, method)(path).status_code == 403


def test_sign_up_records_the_clinician(client, bearer, db, clinician):
    db.add(models.ReferralCode(code="ABCD2345", clinician_id=clinician.id, clinic_id=clinic_of(db, clinician),
                               expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    db.commit()
    me = client.post("/api/patients", json={"referral_code": "ABCD2345", "first_name": "Grace", "birth_year": 1945},
                     headers=bearer("sub-grace")).json()
    row = db.scalar(select(models.Patient).where(models.Patient.user_id == __import__("uuid").UUID(me["id"])))
    assert row.clinician_id == clinician.id and row.timezone == "America/Toronto"


def test_seed_gives_margaret_her_clinician_and_contact(db):
    from backend.app.seed import seed
    margaret = seed(db)
    row = db.get(models.Patient, margaret.id)
    assert row.clinician_id is not None and row.emergency_contact_name == "Daniel"


def test_seed_fills_in_a_backfilled_margaret(db):
    """After migration 0002, an earlier Margaret has a patients row with no clinician; the seed completes it."""
    from backend.app.seed import seed
    margaret = models.User(role="patient", first_name="Margaret", cognito_sub="dev-margaret",
                           participant_id="pmarg00000000000")
    db.add(margaret)
    db.flush()
    db.add(models.Patient(user_id=margaret.id))
    db.commit()
    seed(db)
    row = db.get(models.Patient, margaret.id)
    db.refresh(row)
    assert row.clinician_id is not None and row.emergency_contact_phone == "416-555-0142"


# ------------------------------------------------------------------------------------------------ time zone

def test_patient_changes_time_zone(patient_client, plan, clock):
    clock["now"] = datetime(2026, 11, 24, 5, 0, tzinfo=timezone.utc)  # 00:00 Toronto (24th), 23:00 Regina (23rd)
    assert patient_client.get("/api/today").json()["date"] == "2026-11-24"
    response = patient_client.put("/api/me/timezone", json={"timezone": "America/Regina"})
    assert response.status_code == 200 and response.json() == {"timezone": "America/Regina"}
    today = patient_client.get("/api/today").json()
    assert today["date"] == "2026-11-23" and today["timezone"] == "America/Regina"
    assert patient_client.get("/api/me/progress", params={"days": 1}).json()["timezone"] == "America/Regina"


@pytest.mark.parametrize("zone", ["Mars/Olympus", "localtime", "", "America/Toronto; DROP TABLE", "x" * 65])
def test_time_zone_must_be_a_real_iana_name(patient_client, zone):
    response = patient_client.put("/api/me/timezone", json={"timezone": zone})
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"


def test_a_clinician_sets_their_own_zone_not_a_patients(clinician_client, clinician, client, db):
    assert clinician_client.get("/api/me/timezone").json() == {"timezone": "America/Toronto"}  # not chosen yet
    assert clinician_client.put("/api/me/timezone", json={"timezone": "UTC"}).json() == {"timezone": "UTC"}
    db.refresh(clinician)
    assert clinician.timezone == "UTC"
    assert db.scalar(select(models.Patient)) is None  # no patient row made for them
    assert client.put("/api/me/timezone", json={"timezone": "UTC"}).status_code == 401


def test_sign_up_takes_the_browsers_time_zone(client, bearer, db, clinician):
    import uuid
    for code in ("ZONE2345", "ZONE6789"):
        db.add(models.ReferralCode(code=code, clinician_id=clinician.id, clinic_id=clinic_of(db, clinician),
                                   expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    db.commit()
    me = client.post("/api/patients", json={"referral_code": "ZONE2345", "first_name": "Vic", "birth_year": 1947, "timezone": "America/Vancouver"},
                     headers=bearer("sub-vic")).json()
    assert db.get(models.Patient, uuid.UUID(me["id"])).timezone == "America/Vancouver"
    bad = client.post("/api/patients", json={"referral_code": "ZONE6789", "first_name": "Bo", "birth_year": 1947, "timezone": "Nowhere/Here"},
                      headers=bearer("sub-bo2"))
    assert bad.status_code == 422
    assert db.scalar(select(models.User).where(models.User.cognito_sub == "sub-bo2")) is None
