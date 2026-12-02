"""Baselines: an exercise is introduced in clinic (recorded on the clinician's computer, or done together)
before the patient can do it at home."""

from datetime import date, datetime, timedelta, timezone
import json
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from data_pipeline.tests.frontend_fixtures import session_payload
from backend.app import models
from backend.app.core import clock as app_clock

from .conftest import introduce, assign, make_clinician

pytestmark = pytest.mark.usefixtures("hold_exercise")  # balance_hold: see conftest

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
TODAY = date(2026, 11, 23)


@pytest.fixture
def clock(monkeypatch):
    state = {"now": NOW}
    monkeypatch.setattr(app_clock, "utcnow", lambda: state["now"])
    return state


@pytest.fixture
def ada(db, patient, clinician):
    """The patient, Lee's, with a plan of sit to stand then arm raises, nothing introduced yet."""
    db.add(models.Patient(user_id=patient.id, clinician_id=clinician.id))
    db.flush()
    assign(db, patient.id, clinician.id)
    db.add_all([models.PlanItem(patient_id=patient.id, exercise_id="sit_to_stand", position=0, target_reps=10,
                                minutes=3, start_date=TODAY - timedelta(days=1)),
                models.PlanItem(patient_id=patient.id, exercise_id="arm_abduction", position=1, target_reps=10,
                                minutes=2, start_date=TODAY - timedelta(days=1))])
    db.commit()
    return patient


def upload(client, path, **options):
    return client.post(path, content=json.dumps(session_payload(**options)), headers={"Content-Type": "application/json"})


def record(clinician_client, patient, session_id, n_reps=3):
    return upload(clinician_client, f"/api/patients/{patient.id}/baseline-sessions", session_id=session_id,
                  n_reps=n_reps, participant_id="whatever")


def approve(clinician_client, patient, **body):
    return clinician_client.post(f"/api/patients/{patient.id}/baselines", json=body)


def statuses(client):
    return [(i["exerciseId"], i["status"]) for i in client.get("/api/today").json()["plan"]]


RESULT = {"exerciseId": "arm_abduction", "kind": "reps", "mode": "manual", "target": {"reps": 10},
          "sides": [{"side": None, "reps": 10, "seconds": 0}]}


# ------------------------------------------------------------------------------------------- patient side

def test_exercises_are_locked_until_introduced(patient_client, ada, db, clock):
    assert statuses(patient_client) == [("sit_to_stand", "locked"), ("arm_abduction", "locked")]
    introduce(db, ada, "arm_abduction")
    # "next" skips the locked exercise.
    assert statuses(patient_client) == [("sit_to_stand", "locked"), ("arm_abduction", "next")]


def test_locked_exercises_cannot_be_saved_or_uploaded_but_unwell_always_works(patient_client, ada, clock):
    response = patient_client.post("/api/results", json={**RESULT, "planIndex": 1})
    assert response.status_code == 403 and response.json()["code"] == "needs_baseline"
    assert response.json()["error"] == "Your care team will show you this exercise first."
    # Not in the plan doesn't get round it either.
    assert patient_client.post("/api/results", json=RESULT).status_code == 403
    response = upload(patient_client, "/api/sessions", session_id="home-1")
    assert response.status_code == 403 and response.json()["code"] == "needs_baseline"
    assert patient_client.post("/api/alerts/unwell", json={"exerciseId": "arm_abduction"}).status_code == 201


def test_done_today_stays_done_even_if_locked_later(patient_client, ada, db, clock):
    introduce(db, ada, "arm_abduction")
    assert patient_client.post("/api/results", json={**RESULT, "planIndex": 1}).status_code == 201
    for baseline in db.scalars(select(models.Baseline)):
        baseline.replaced_at = NOW
    db.commit()
    assert statuses(patient_client) == [("sit_to_stand", "locked"), ("arm_abduction", "done")]


# ------------------------------------------------------------------------------------------ clinician side

def test_record_in_clinic_approve_then_the_patient_can_start(clinician_client, clinician, patient_client, ada, db,
                                                             clock):
    response = record(clinician_client, ada, "clinic-1")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["baselineCheck"] == {"usableReps": 3, "needed": 3, "ok": True}
    assert body["participant_id"] == f"frontend:{ada.participant_id}"  # the patient's, not the clinician's
    session = db.scalar(select(models.Session).where(models.Session.session_id == "clinic-1"))
    assert session.purpose == "baseline" and session.recorded_by == clinician.id
    assert session.summary["baselineCheck"] == {"usableReps": 3, "needed": 3, "ok": True}  # used for approval
    assert statuses(patient_client)[0] == ("sit_to_stand", "locked")  # recorded is not approved

    response = approve(clinician_client, ada, exerciseId="sit_to_stand", sessionId="clinic-1", note="Good depth")
    assert response.status_code == 201, response.text
    assert response.json() == {
        "id": response.json()["id"], "exerciseId": "sit_to_stand", "method": "camera", "sessionId": "clinic-1",
        "usableReps": 3, "note": "Good depth", "approvedAt": "2026-11-23T15:00:00+00:00",
        "approvedBy": {"id": str(clinician.id), "firstName": "Lee"}, "replacedAt": None}
    assert statuses(patient_client) == [("sit_to_stand", "next"), ("arm_abduction", "locked")]
    assert upload(patient_client, "/api/sessions", session_id="home-1").status_code == 200
    # The patient sees the clinic recording among their own sessions.
    assert {s["session_id"] for s in patient_client.get("/api/sessions").json()} == {"clinic-1", "home-1"}


def test_too_few_usable_reps_cannot_be_approved_record_again(clinician_client, ada, clock):
    body = record(clinician_client, ada, "clinic-1", n_reps=2).json()
    assert body["baselineCheck"] == {"usableReps": 2, "needed": 3, "ok": False}
    response = approve(clinician_client, ada, exerciseId="sit_to_stand", sessionId="clinic-1")
    assert response.status_code == 400 and response.json()["code"] == "not_enough_reps"
    assert "2 clear reps; 3 are needed" in response.json()["error"]
    record(clinician_client, ada, "clinic-2")
    assert approve(clinician_client, ada, exerciseId="sit_to_stand", sessionId="clinic-2").status_code == 201


def test_approving_again_replaces_and_keeps_history(clinician_client, ada, clock):
    record(clinician_client, ada, "clinic-1")
    first = approve(clinician_client, ada, exerciseId="sit_to_stand", sessionId="clinic-1").json()
    clock["now"] = NOW + timedelta(days=30)
    record(clinician_client, ada, "clinic-2")
    approve(clinician_client, ada, exerciseId="sit_to_stand", sessionId="clinic-2")
    history = clinician_client.get(f"/api/patients/{ada.id}/baselines/history").json()
    assert [(b["sessionId"], b["replacedAt"]) for b in history] == [
        ("clinic-2", None), ("clinic-1", "2026-12-23T15:00:00+00:00")]
    assert history[1]["id"] == first["id"]
    overview = clinician_client.get(f"/api/patients/{ada.id}/baselines").json()
    assert overview["exercises"][0]["baseline"]["sessionId"] == "clinic-2"


def test_exercises_without_a_camera_counter_are_done_together_in_clinic(clinician_client, patient_client, ada, clock, db):
    db.add(models.PlanItem(patient_id=ada.id, exercise_id="balance_hold", position=2, target_seconds=10,
                           minutes=2, start_date=TODAY - timedelta(days=1)))
    db.commit()
    response = approve(clinician_client, ada, exerciseId="balance_hold", note="Holding the counter")
    assert response.status_code == 201
    assert response.json()["method"] == "in_person" and response.json()["sessionId"] is None
    assert statuses(patient_client)[2] == ("balance_hold", "next")
    # The camera can't record them, so neither a recording nor an approval with one is accepted.
    payload = {**session_payload(session_id="clinic-x"), "exercise_id": "balance_hold"}
    response = clinician_client.post(f"/api/patients/{ada.id}/baseline-sessions", content=json.dumps(payload),
                                     headers={"Content-Type": "application/json"})
    assert response.status_code == 400 and response.json()["code"] == "no_camera_counter"


@pytest.mark.parametrize("body, code", [
    ({"exerciseId": "sit_to_stand"}, "needs_recording"),             # camera exercises need a recording
    ({"exerciseId": "sit_to_stand", "sessionId": "nope"}, "unknown_session"),
    ({"exerciseId": "sit_to_stand", "sessionId": "home-1"}, "unknown_session"),  # a home session isn't a baseline
    ({"exerciseId": "balance_hold", "sessionId": "clinic-1"}, "no_camera_counter"),
    ({"exerciseId": "arm_abduction", "sessionId": "clinic-1"}, "unknown_session"),
])
def test_approval_is_checked(clinician_client, patient_client, ada, db, clock, body, code):
    record(clinician_client, ada, "clinic-1")
    introduce(db, ada, "sit_to_stand")
    upload(patient_client, "/api/sessions", session_id="home-1")
    response = approve(clinician_client, ada, **body)
    assert response.status_code == 400 and response.json()["code"] == code


def test_only_the_patients_own_clinician(app, ada, patient_client, bearer, db, clock):
    other = make_clinician(db, "Kim", "sub-kim")
    db.add(other)
    db.commit()
    kim = TestClient(app, headers=bearer("sub-kim"))
    assert record(kim, ada, "clinic-1").status_code == 404
    assert approve(kim, ada, exerciseId="arm_abduction").status_code == 404
    assert kim.get(f"/api/patients/{ada.id}/baselines").status_code == 404
    assert kim.get(f"/api/patients/{uuid.uuid4()}/baselines").status_code == 404
    assert approve(patient_client, ada, exerciseId="arm_abduction").status_code == 403
    assert record(patient_client, ada, "clinic-1").status_code == 403
    assert db.scalars(select(models.Session)).all() == []


def test_overview_and_attention(clinician_client, ada, db, clock):
    overview = clinician_client.get(f"/api/patients/{ada.id}/baselines").json()
    assert overview["neededReps"] == 3
    assert overview["cameraExercises"] == ["arm_abduction", "shoulder_abduction", "side_leg_raise", "sit_to_stand"]
    assert [(e["exerciseId"], e["camera"], e["status"]) for e in overview["exercises"]] == [
        ("sit_to_stand", True, "needed"), ("arm_abduction", True, "needed")]
    listed = clinician_client.get("/api/patients").json()["patients"][0]
    assert listed["reasons"][0] == "needs_baseline" and listed["exercisesNeedingBaseline"] == 2
    detail = clinician_client.get(f"/api/patients/{ada.id}").json()
    assert detail["reasons"][0] == "needs_baseline"
    assert [e["status"] for e in detail["baselines"]] == ["needed", "needed"]

    introduce(db, ada, "arm_abduction")
    introduce(db, ada, "balance_hold")  # not in the plan: listed after the plan's
    overview = clinician_client.get(f"/api/patients/{ada.id}/baselines").json()
    assert [(e["exerciseId"], e["status"]) for e in overview["exercises"]] == [
        ("sit_to_stand", "needed"), ("arm_abduction", "approved"), ("balance_hold", "approved")]
    assert clinician_client.get("/api/patients").json()["patients"][0]["exercisesNeedingBaseline"] == 1


# ------------------------------------------------------------------------------- the pipeline's baseline

def test_the_sessions_the_pipeline_should_use_and_leave_out(clinician_client, patient_client, ada, db, clock):
    """Ready for the data track: approved camera baselines, and every other clinic recording."""
    from backend.app.baselines import pipeline_baseline_sessions

    record(clinician_client, ada, "clinic-1")
    approve(clinician_client, ada, exerciseId="sit_to_stand", sessionId="clinic-1")
    record(clinician_client, ada, "clinic-2")  # a later attempt, never approved
    upload(patient_client, "/api/sessions", session_id="home-1")  # home sessions are neither
    assert pipeline_baseline_sessions(db, ada.id, ada.participant_id) == (["clinic-1"], ["clinic-2"])
    assert pipeline_baseline_sessions(db, ada.id, ada.participant_id, "clinic-3") == (
        ["clinic-1"], ["clinic-2", "clinic-3"])  # one being uploaded now isn't approved yet
    # Replaced by "done together in clinic": nothing approved, every clinic recording left out.
    for baseline in db.scalars(select(models.Baseline)):
        baseline.replaced_at = NOW
    db.add(models.Baseline(patient_id=ada.id, exercise_id="sit_to_stand", method="in_person"))
    db.commit()
    assert pipeline_baseline_sessions(db, ada.id, ada.participant_id) == ([], ["clinic-1", "clinic-2"])


def test_the_clinician_sees_each_home_rep_against_the_baseline(clinician_client, patient_client, ada, db, clock):
    introduce(db, ada, "sit_to_stand")
    upload(patient_client, "/api/sessions", session_id="home-1", captured_at="2026-11-24T14:00:00Z")
    patient_client.post("/api/results", json={**RESULT, "exerciseId": "sit_to_stand", "planIndex": 0,
                                              "sessionId": "home-1", "recordingId": "home-1"})
    patient_client.post("/api/results", json={**RESULT, "exerciseId": "sit_to_stand", "planIndex": 0,
                                              "recordingId": "home-2"})  # its upload hasn't arrived
    results = clinician_client.get(f"/api/patients/{ada.id}").json()["recentResults"]
    assert results[0]["measured"] is None
    measured = results[1]["measured"]
    assert measured["calibrationStatus"] == "ok"
    assert measured["baseline"]["method"] == "first_n_reps" and measured["baseline"]["repsUsed"] == 3
    assert len(measured["reps"]) == 3
    assert set(measured["reps"][0]) == {"repIndex", "usable", "exclusionReason", "durationMs", "kneeRomDeg",
                                        "trunkLeanDeg", "kneeRomRatio", "durationRatio", "trunkLeanDeltaDeg"}
    assert all(rep["usable"] and rep["kneeRomRatio"] is not None for rep in measured["reps"])


@pytest.fixture
def heuristic_feedback(monkeypatch):
    """Feedback as deployed (FORM_FEEDBACK_MODE=heuristic), not the llm default; set before the app is built."""
    monkeypatch.setenv("FORM_FEEDBACK_MODE", "heuristic")


@pytest.mark.usefixtures("heuristic_feedback")
@pytest.mark.parametrize("exercise", ["arm_abduction", "side_leg_raise"])
def test_abduction_baseline_approval_and_authenticated_live_stream(clinician_client, patient_client, ada, db, clock, exercise):
    from data_pipeline.tests.abduction_fixtures import abduction_payload

    reference_id = exercise + "-clinic"
    payload = abduction_payload(exercise, session=reference_id)
    response = clinician_client.post(f"/api/patients/{ada.id}/baseline-sessions", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["baselineCheck"]["ok"]
    # The clinician's review shows each rep's lift and side lean (RecordBaseline.jsx, abductionCounter.js).
    lift, lean = (("arm_peak_elevation_deg", "arm_trunk_side_lean_deg") if exercise == "arm_abduction"
                  else ("leg_peak_abduction_deg", "leg_trunk_side_lean_deg"))
    assert all(rep[lift] > 0 and lean in rep for rep in response.json()["reps"] if rep["is_usable"])
    stored = db.scalar(select(models.Session).where(models.Session.session_id == reference_id))
    assert stored.exercise_id == exercise
    assert approve(clinician_client, ada, exerciseId=exercise, sessionId=reference_id).status_code == 201
    home = abduction_payload(exercise, session=exercise + "-home")
    home["captured_at"] = "2026-11-29T13:00:00Z"
    response = patient_client.post("/api/coaching", json=home)
    assert response.status_code == 200
    events = [json.loads(line) for line in response.text.splitlines()]
    assert [event["type"] for event in events] == ["snapshot", "rep_feedback", "complete"]
    reps = events[-1]["summary"]["reps"]
    assert len(reps) == 3
    assert all(rep["assessment"]["assessment_basis"] == "exercise_classifier" for rep in reps)
