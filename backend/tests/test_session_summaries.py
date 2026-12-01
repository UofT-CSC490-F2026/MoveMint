"""Camera results carry the browser's session summary and the recording's id; uploads may be gzipped and
may arrive after the result; adherence counts an exercise only once it's introduced."""

from datetime import date, datetime, timedelta, timezone
import gzip
import json

import pytest
from sqlalchemy import select

from data_pipeline.tests.frontend_fixtures import session_payload
from backend.app import models, sessions_api
from backend.app.core import clock as app_clock

from .conftest import introduce, assign

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)
TODAY = date(2026, 11, 23)
SUMMARY = {"version": 1, "recordingId": "rec-1", "calibrationMs": 3000, "liveReps": 2,
           "reps": [{"rep": 1, "atMs": 5200, "durationMs": 2200}, {"rep": 2, "atMs": 7900, "durationMs": 2700}],
           "feedback": [{"atMs": 3000, "text": "Now begin", "tone": "good"},
                        {"atMs": 6100, "text": "I can’t see you. Step back into view.", "tone": "adjust"}]}


@pytest.fixture
def clock(monkeypatch):
    state = {"now": NOW}
    monkeypatch.setattr(app_clock, "utcnow", lambda: state["now"])
    return state


@pytest.fixture
def plan(db, patient, clinician):
    db.add(models.Patient(user_id=patient.id, clinician_id=clinician.id))
    db.flush()
    assign(db, patient.id, clinician.id)
    item = models.PlanItem(patient_id=patient.id, exercise_id="sit_to_stand", position=0, target_reps=10, minutes=3,
                           start_date=TODAY - timedelta(days=6))
    db.add(item)
    db.commit()
    return item


def result(**extra):
    return {"exerciseId": "sit_to_stand", "kind": "reps", "mode": "live", "target": {"reps": 10},
            "sides": [{"side": None, "reps": 2, "seconds": 0}], "planIndex": 0, **extra}


def upload(client, session_id, *, compress=False, **options):
    body = json.dumps(session_payload(session_id=session_id, **options)).encode()
    headers = {"Content-Type": "application/json"}
    if compress:
        body, headers["Content-Encoding"] = gzip.compress(body), "gzip"
    return client.post("/api/sessions", content=body, headers=headers)


def saved(db):
    db.expire_all()
    return db.scalar(select(models.ExerciseResult))


# ------------------------------------------------------------------------------------------------ summary

def test_the_summary_is_saved_and_shown(patient_client, clinician_client, patient, plan, db, clock):
    introduce(db, patient, "sit_to_stand")
    assert upload(patient_client, "rec-1").status_code == 200
    response = patient_client.post("/api/results", json=result(sessionId="rec-1", recordingId="rec-1",
                                                               liveSummary=SUMMARY))
    assert response.status_code == 201, response.text
    shown = response.json()["plan"][0]["result"]
    assert shown["liveSummary"] == {**SUMMARY, "coaching": [], "incomplete": []}
    assert shown["recordingId"] == "rec-1" and shown["sessionId"] == "rec-1"
    detail = clinician_client.get(f"/api/patients/{patient.id}").json()
    assert detail["recentResults"][0]["liveSummary"]["feedback"][1]["tone"] == "adjust"


def test_incomplete_attempts_are_saved_with_their_cue(patient_client, patient, plan, db, clock):
    introduce(db, patient, "sit_to_stand")
    incomplete = [{"repIndex": 2, "atMs": 9100, "cue": "Try standing a little taller.", "issue": "extension"},
                  {"repIndex": 3, "atMs": 11800, "cue": None, "issue": None}]
    response = patient_client.post("/api/results", json=result(liveSummary={**SUMMARY, "incomplete": incomplete}))
    assert response.status_code == 201, response.text
    assert response.json()["plan"][0]["result"]["liveSummary"]["incomplete"] == incomplete


@pytest.mark.parametrize("bad", [
    {**SUMMARY, "version": 2},
    {**SUMMARY, "feedback": [{"atMs": 1, "text": "x", "tone": "loud"}]},
    {**SUMMARY, "reps": [{"rep": 0, "atMs": 1, "durationMs": 1}]},
    {**SUMMARY, "feedback": [{"atMs": 1, "text": "x" * 201, "tone": "good"}]},
    {**SUMMARY, "incomplete": [{"repIndex": 0, "atMs": 1, "issue": "Not A Label"}]},
])
def test_a_malformed_summary_is_refused(patient_client, patient, plan, db, clock, bad):
    introduce(db, patient, "sit_to_stand")
    assert patient_client.post("/api/results", json=result(liveSummary=bad)).status_code == 422


# ----------------------------------------------------------------------------------------- linking uploads

def test_an_upload_arriving_later_is_linked_to_its_result(patient_client, patient, plan, db, clock):
    introduce(db, patient, "sit_to_stand")
    assert patient_client.post("/api/results", json=result(recordingId="rec-1", liveSummary=SUMMARY)).status_code == 201
    assert saved(db).session_id is None
    assert upload(patient_client, "rec-1").status_code == 200
    assert saved(db).session_id == "rec-1"


def test_an_upload_that_arrived_first_is_linked_when_the_result_is_saved(patient_client, patient, plan, db, clock):
    introduce(db, patient, "sit_to_stand")
    upload(patient_client, "rec-1")  # done, but the browser had stopped waiting
    patient_client.post("/api/results", json=result(recordingId="rec-1"))
    assert saved(db).session_id == "rec-1"


def test_someone_elses_recording_is_never_linked(app, patient_client, patient, plan, db, bearer, clock):
    from fastapi.testclient import TestClient

    introduce(db, patient, "sit_to_stand")
    bo = models.User(role="patient", first_name="Bo", cognito_sub="sub-bo", participant_id="pbo0000000000000")
    db.add(bo)
    db.commit()
    introduce(db, bo, "sit_to_stand")
    upload(TestClient(app, headers=bearer("sub-bo")), "rec-bo")
    patient_client.post("/api/results", json=result(recordingId="rec-bo"))
    assert saved(db).session_id is None


# --------------------------------------------------------------------------------------------------- gzip

def test_gzipped_uploads(patient_client, patient, db, monkeypatch):
    introduce(db, patient, "sit_to_stand")
    response = upload(patient_client, "rec-gz", compress=True)
    assert response.status_code == 200, response.text
    assert response.json()["session_id"] == "rec-gz"
    bad = patient_client.post("/api/sessions", content=b"not gzip at all",
                              headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
    assert bad.status_code == 400 and bad.json()["code"] == "bad_gzip"
    # Small when compressed, too big once unpacked.
    monkeypatch.setattr(sessions_api, "MAX_BODY_BYTES", 5000)
    bomb = patient_client.post("/api/sessions", content=gzip.compress(b" " * 100_000),
                               headers={"Content-Type": "application/json", "Content-Encoding": "gzip"})
    assert bomb.status_code == 413


# --------------------------------------------------------------------------------------------- adherence

@pytest.mark.usefixtures("hold_exercise")  # balance_hold is approved in person; every catalog exercise needs the camera
def test_locked_exercises_dont_count_against_adherence(patient_client, clinician_client, clinician, patient, plan, db,
                                                       clock):
    progress = patient_client.get("/api/me/progress?days=7").json()
    assert progress["totals"]["planned"] == 0 and progress["totals"]["adherence"] is None
    listed = clinician_client.get("/api/patients").json()["patients"][0]
    assert listed["reasons"] == ["needs_baseline", "new"]  # not "no activity": nothing could be done yet

    # Introduced in clinic yesterday: planned from yesterday on, not before.
    clock["now"] = NOW - timedelta(days=1)
    response = clinician_client.post(f"/api/patients/{patient.id}/baselines", json={"exerciseId": "balance_hold"})
    assert response.status_code == 201, response.text
    db.add(models.PlanItem(patient_id=patient.id, exercise_id="balance_hold", position=1, target_seconds=10, minutes=2,
                           start_date=TODAY - timedelta(days=6)))
    db.commit()
    clock["now"] = NOW
    days = patient_client.get("/api/me/progress?days=3").json()["days"]
    assert [d["planned"] for d in days] == [0, 1, 1]
