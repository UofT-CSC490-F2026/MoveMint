from datetime import date, datetime, timedelta, timezone
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.core import clock as app_clock

from .conftest import introduce, make_clinician, assign

pytestmark = pytest.mark.usefixtures("hold_exercise")  # balance_hold: see conftest

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)  # 10:00 in Toronto
TODAY = date(2026, 11, 23)


@pytest.fixture
def clock(monkeypatch):
    state = {"now": NOW}
    monkeypatch.setattr(app_clock, "utcnow", lambda: state["now"])
    return state


def make_patient(db, clinician, name, *, plan=True, contact=False, introduced=True, joined_days_ago=60):
    user = models.User(role="patient", first_name=name, cognito_sub=f"sub-{name.lower()}",
                       participant_id=f"p{uuid.uuid4().hex[:16]}", created_at=NOW - timedelta(days=joined_days_ago))
    db.add(user)
    db.flush()
    db.add(models.Patient(user_id=user.id, clinician_id=clinician.id if clinician else None,
                          emergency_contact_name="Sam" if contact else None,
                          emergency_contact_phone="416-555-0199" if contact else None))
    if clinician:
        db.flush()
        assign(db, user.id, clinician.id)
    if plan:
        db.add_all([models.PlanItem(patient_id=user.id, exercise_id="arm_abduction", position=0, target_reps=10,
                                    minutes=2, start_date=TODAY - timedelta(days=14)),
                    models.PlanItem(patient_id=user.id, exercise_id="balance_hold", position=1, target_seconds=10,
                                    minutes=2, start_date=TODAY - timedelta(days=14))])
    db.commit()
    if plan and introduced:
        introduce(db, user, "arm_abduction", "balance_hold")
    return user


def items(db, user):
    return list(db.scalars(select(models.PlanItem).where(models.PlanItem.patient_id == user.id)
                           .order_by(models.PlanItem.start_date, models.PlanItem.position)))


def done(db, user, item, when, feeling=None):
    db.add(models.ExerciseResult(patient_id=user.id, plan_item_id=item.id, exercise_id=item.exercise_id,
                                 kind="hold" if item.target_seconds else "reps", mode="manual",
                                 sides=[{"side": None, "reps": 10, "seconds": 0}], feeling=feeling, created_at=when))
    db.commit()


# ---------------------------------------------------------------------------------------------------- list

def test_list_sorted_by_who_needs_attention(clinician_client, clinician, db, clock):
    ok = make_patient(db, clinician, "Ok")
    low = make_patient(db, clinician, "Low")
    quiet = make_patient(db, clinician, "Quiet")
    unwell = make_patient(db, clinician, "Unwell")
    noplan = make_patient(db, clinician, "Noplan", plan=False)
    for day in range(7):  # Ok: everything, every day
        for item in items(db, ok):
            done(db, ok, item, NOW - timedelta(days=day))
    done(db, low, items(db, low)[0], NOW - timedelta(days=1))  # Low: 1 of 14
    for day in range(7):
        for item in items(db, unwell):
            done(db, unwell, item, NOW - timedelta(days=day))
    db.add(models.UnwellReport(patient_id=unwell.id, reported_at=NOW - timedelta(days=2)))
    db.commit()

    body = clinician_client.get("/api/patients").json()
    assert body["windowDays"] == 7
    order = [(p["firstName"], p["reasons"]) for p in body["patients"]]
    assert order == [("Unwell", ["unwell"]), ("Quiet", ["no_activity"]), ("Low", ["low_adherence"]),
                     ("Noplan", ["no_plan"]), ("Ok", [])]
    low_row = next(p for p in body["patients"] if p["firstName"] == "Low")
    assert low_row["last7Days"] == {"planned": 14, "done": 1, "adherence": 0.071, "activeDays": 1, "unwellReports": 0}
    assert next(p for p in body["patients"] if p["firstName"] == "Quiet")["lastActivityAt"] is None


def test_new_patients_tagged_new_without_adherence_reasons_for_a_month(clinician_client, clinician, db, clock):
    fresh = make_patient(db, clinician, "Fresh", joined_days_ago=10)  # nothing done: would be no_activity
    starting = make_patient(db, clinician, "Starting", joined_days_ago=29)
    done(db, starting, items(db, starting)[0], NOW - timedelta(days=1))  # 1 of 14: would be low_adherence
    settled = make_patient(db, clinician, "Settled", joined_days_ago=31)
    done(db, settled, items(db, settled)[0], NOW - timedelta(days=1))
    rows = {p["firstName"]: p["reasons"] for p in clinician_client.get("/api/patients").json()["patients"]}
    assert rows == {"Fresh": ["new"], "Starting": ["new"], "Settled": ["low_adherence"]}
    db.add(models.UnwellReport(patient_id=fresh.id, reported_at=NOW - timedelta(hours=2)))
    db.commit()
    assert clinician_client.get(f"/api/patients/{fresh.id}").json()["reasons"] == ["unwell", "new"]


def test_only_own_patients(app, clinician_client, clinician, db, bearer, clock):
    mine = make_patient(db, clinician, "Mine")
    other = make_clinician(db, "Other", "sub-other-clinician")
    db.add(other)
    db.flush()
    theirs = make_patient(db, other, "Theirs")
    make_patient(db, None, "Nobody")
    assert [p["firstName"] for p in clinician_client.get("/api/patients").json()["patients"]] == ["Mine"]
    assert clinician_client.get(f"/api/patients/{theirs.id}").status_code == 404
    assert clinician_client.put(f"/api/patients/{theirs.id}/plan", json={"items": []}).status_code == 404
    assert clinician_client.get(f"/api/patients/{uuid.uuid4()}").status_code == 404
    other_client = TestClient(app, headers=bearer("sub-other-clinician"))
    assert other_client.get(f"/api/patients/{mine.id}").status_code == 404


@pytest.mark.parametrize("path", ["/api/patients", f"/api/patients/{uuid.uuid4()}"])
def test_clinicians_only(client, patient_client, path):
    assert client.get(path).status_code == 401
    assert patient_client.get(path).status_code == 403


# -------------------------------------------------------------------------------------------------- detail

def test_patient_detail(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada", contact=True)
    first = items(db, user)[0]
    done(db, user, first, NOW - timedelta(hours=1), feeling="hard")
    db.add(models.UnwellReport(patient_id=user.id, plan_item_id=first.id, exercise_id="arm_abduction",
                               details={"note": "dizzy"}, reported_at=NOW - timedelta(minutes=30)))
    db.commit()
    body = clinician_client.get(f"/api/patients/{user.id}", params={"days": 7}).json()
    assert body["patient"]["firstName"] == "Ada" and body["patient"]["timezone"] == "America/Toronto"
    assert body["reasons"] == ["unwell", "low_adherence"]  # 1 of 14 planned in the last 7 days
    assert body["emergencyContact"]["name"] == "Sam"
    assert [i["exerciseId"] for i in body["plan"]["current"]] == ["arm_abduction", "balance_hold"]
    assert body["plan"]["upcoming"] == [] and body["plan"]["today"] == "2026-11-23"
    assert len(body["progress"]["days"]) == 7 and body["progress"]["days"][-1]["done"] == 1
    assert body["recentResults"][0]["feeling"] == "hard" and body["recentResults"][0]["planItemId"] == first.id
    assert body["unwellReports"][0]["details"] == {"note": "dizzy"}


# ---------------------------------------------------------------------------------------------------- plan

def test_new_plan_keeps_unchanged_items_and_todays_progress(clinician_client, clinician, db, clock, bearer, app):
    user = make_patient(db, clinician, "Ada")
    arms, hold = items(db, user)
    done(db, user, arms, NOW - timedelta(hours=1))
    response = clinician_client.put(f"/api/patients/{user.id}/plan", json={"items": [
        {"exerciseId": "sit_to_stand", "target": {"reps": 8}, "minutes": 3},
        {"exerciseId": "arm_abduction", "target": {"reps": 10}, "minutes": 2}]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["startDate"] == "2026-11-23"
    assert [(i["exerciseId"], i["order"]) for i in body["items"]] == [("sit_to_stand", 0), ("arm_abduction", 1)]
    assert body["items"][1]["id"] == arms.id  # kept, not recreated
    db.expire_all()
    assert db.get(models.PlanItem, hold.id).end_date == TODAY - timedelta(days=1)  # dropped: history kept
    # The patient's Today: arms raise still done; the new exercise waits until it's introduced in clinic.
    today = TestClient(app, headers=bearer(user.cognito_sub)).get("/api/today").json()
    assert [(i["exerciseId"], i["status"]) for i in today["plan"]] == [("sit_to_stand", "locked"), ("arm_abduction", "done")]


def test_future_plan_leaves_today_alone(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada")
    monday = TODAY + timedelta(days=7)
    body = clinician_client.put(f"/api/patients/{user.id}/plan", json={
        "startDate": monday.isoformat(), "items": [{"exerciseId": "arm_abduction", "target": {"reps": 15}, "minutes": 3}]}).json()
    assert body["startDate"] == monday.isoformat() and body["items"][0]["target"] == {"reps": 15}
    detail = clinician_client.get(f"/api/patients/{user.id}").json()
    assert len(detail["plan"]["current"]) == 2  # today unchanged
    assert [i["startDate"] for i in detail["plan"]["upcoming"]] == [monday.isoformat()]
    assert all(i["endDate"] == (monday - timedelta(days=1)).isoformat() for i in detail["plan"]["current"])
    # Changing the future plan again replaces the not-yet-started item rather than stacking another.
    clinician_client.put(f"/api/patients/{user.id}/plan", json={
        "startDate": monday.isoformat(), "items": [{"exerciseId": "arm_abduction", "target": {"reps": 12}, "minutes": 3}]})
    upcoming = clinician_client.get(f"/api/patients/{user.id}").json()["plan"]["upcoming"]
    assert [i["target"] for i in upcoming] == [{"reps": 12}]


def test_empty_plan_means_rest(clinician_client, clinician, db, clock, bearer, app):
    user = make_patient(db, clinician, "Ada")
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    assert clinician_client.put(f"/api/patients/{user.id}/plan", json={"items": [], "startDate": tomorrow}).status_code == 200
    clock["now"] = NOW + timedelta(days=1)
    assert TestClient(app, headers=bearer(user.cognito_sub)).get("/api/today").json()["plan"] == []
    # No plan from today; the week before still shows as missed.
    assert clinician_client.get("/api/patients").json()["patients"][0]["reasons"] == ["low_adherence", "no_plan"]


@pytest.mark.parametrize("body, status, code", [
    ({"items": [], "startDate": "2026-11-22"}, 400, "past_start"),
    ({"items": [], "startDate": "2028-01-01"}, 400, "far_start"),
    ({"items": [{"exerciseId": "arm_abduction", "target": {}, "minutes": 2}]}, 422, "invalid_request"),
    ({"items": [{"exerciseId": "arm_abduction", "target": {"reps": 5, "seconds": 5}, "minutes": 2}]}, 422, "invalid_request"),
    ({"items": [{"exerciseId": "arm_abduction", "target": {"reps": 5}, "minutes": 0}]}, 422, "invalid_request"),
    ({"items": [{"exerciseId": "Arms!", "target": {"reps": 5}, "minutes": 2}]}, 422, "invalid_request"),
    ({"items": [{"exerciseId": "arm_circles", "target": {"reps": 5}, "minutes": 2}]}, 422, "invalid_request"),
    ({"items": [{"exerciseId": "arm_abduction", "target": {"seconds": 5}, "minutes": 2}]}, 422, "invalid_request"),
    ({"items": [{"exerciseId": "balance_hold", "target": {"reps": 5}, "minutes": 2}]}, 422, "invalid_request"),
], ids=["past", "far", "no-target", "two-targets", "zero-minutes", "bad-id", "not-in-registry", "reps-in-seconds",
        "hold-in-reps"])
def test_plan_validation(clinician_client, clinician, db, clock, body, status, code):
    user = make_patient(db, clinician, "Ada")
    response = clinician_client.put(f"/api/patients/{user.id}/plan", json=body)
    assert response.status_code == status and response.json()["code"] == code


def test_changing_a_target_today_keeps_it_done(clinician_client, clinician, db, clock, bearer, app):
    user = make_patient(db, clinician, "Ada")
    arms, hold = items(db, user)
    done(db, user, arms, NOW - timedelta(hours=1))
    body = clinician_client.put(f"/api/patients/{user.id}/plan", json={"items": [
        {"exerciseId": "arm_abduction", "target": {"reps": 12}, "minutes": 3},
        {"exerciseId": "balance_hold", "target": {"seconds": 10}, "minutes": 2}]}).json()
    assert body["items"][0]["id"] == arms.id and body["items"][0]["target"] == {"reps": 12}
    today = TestClient(app, headers=bearer(user.cognito_sub)).get("/api/today").json()
    assert [(i["exerciseId"], i["target"], i["status"]) for i in today["plan"]] == [
        ("arm_abduction", {"reps": 12}, "done"), ("balance_hold", {"seconds": 10}, "next")]
    # What she actually did is unchanged: the result keeps the target it was done against.
    assert db.scalar(select(models.ExerciseResult)).sides[0]["reps"] == 10


def test_changing_a_target_from_a_later_date_leaves_today_alone(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada")
    arms, _ = items(db, user)
    later = (TODAY + timedelta(days=3)).isoformat()
    clinician_client.put(f"/api/patients/{user.id}/plan", json={"startDate": later, "items": [
        {"exerciseId": "arm_abduction", "target": {"reps": 12}, "minutes": 2}]})
    db.expire_all()
    assert db.get(models.PlanItem, arms.id).target_reps == 10


# --------------------------------------------------------------------------------------- acknowledgement

def report(db, user, when, **extra):
    row = models.UnwellReport(patient_id=user.id, reported_at=when, **extra)
    db.add(row)
    db.commit()
    return row


def test_acknowledging_clears_the_flag_only_when_all_are_seen(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada")
    for day in range(7):  # otherwise on track, so "unwell" is the only reason
        for item in items(db, user):
            done(db, user, item, NOW - timedelta(days=day))
    first = report(db, user, NOW - timedelta(days=2), exercise_id="arm_abduction")
    second = report(db, user, NOW - timedelta(hours=3))
    listed = clinician_client.get("/api/patients").json()["patients"][0]
    assert listed["reasons"] == ["unwell"] and listed["unacknowledgedUnwell"] == 2

    response = clinician_client.post(f"/api/patients/{user.id}/unwell-reports/{first.id}/acknowledge")
    assert response.status_code == 200
    body = response.json()
    assert body["unacknowledgedUnwell"] == 1
    assert body["report"]["acknowledgedAt"] == "2026-11-23T15:00:00+00:00"
    assert body["report"]["acknowledgedBy"] == {"id": str(clinician.id), "firstName": "Lee"}
    assert clinician_client.get("/api/patients").json()["patients"][0]["reasons"] == ["unwell"]

    clinician_client.post(f"/api/patients/{user.id}/unwell-reports/{second.id}/acknowledge")
    listed = clinician_client.get("/api/patients").json()["patients"][0]
    assert listed["reasons"] == [] and listed["unacknowledgedUnwell"] == 0
    assert listed["last7Days"]["unwellReports"] == 2  # still counted, just no longer flagged

    detail = clinician_client.get(f"/api/patients/{user.id}").json()
    assert detail["reasons"] == [] and detail["unacknowledgedUnwell"] == 0
    assert all(r["acknowledgedBy"]["firstName"] == "Lee" for r in detail["unwellReports"])


def test_an_old_unacknowledged_report_still_flags(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada")
    for day in range(7):
        for item in items(db, user):
            done(db, user, item, NOW - timedelta(days=day))
    report(db, user, NOW - timedelta(days=30))
    listed = clinician_client.get("/api/patients").json()["patients"][0]
    assert listed["reasons"] == ["unwell"] and listed["last7Days"]["unwellReports"] == 0


def test_acknowledging_twice_keeps_the_first(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada")
    row = report(db, user, NOW - timedelta(hours=1))
    clinician_client.post(f"/api/patients/{user.id}/unwell-reports/{row.id}/acknowledge")
    clock["now"] = NOW + timedelta(hours=2)
    again = clinician_client.post(f"/api/patients/{user.id}/unwell-reports/{row.id}/acknowledge").json()
    assert again["report"]["acknowledgedAt"] == "2026-11-23T15:00:00+00:00"


def test_acknowledge_is_limited_to_own_patients_and_their_reports(app, clinician_client, clinician, db, bearer, clock,
                                                                  patient_client):
    mine = make_patient(db, clinician, "Mine")
    other = make_clinician(db, "Other", "sub-other-clinician")
    db.add(other)
    db.flush()
    theirs = make_patient(db, other, "Theirs")
    their_report = report(db, theirs, NOW)
    my_report = report(db, mine, NOW)
    # another clinician's patient, and a report that isn't this patient's: both 404
    assert clinician_client.post(f"/api/patients/{theirs.id}/unwell-reports/{their_report.id}/acknowledge").status_code == 404
    assert clinician_client.post(f"/api/patients/{mine.id}/unwell-reports/{their_report.id}/acknowledge").status_code == 404
    assert clinician_client.post(f"/api/patients/{mine.id}/unwell-reports/999999/acknowledge").status_code == 404
    # patients can't acknowledge anything
    assert patient_client.post(f"/api/patients/{mine.id}/unwell-reports/{my_report.id}/acknowledge").status_code == 403
    db.expire_all()
    assert db.get(models.UnwellReport, their_report.id).acknowledged_at is None


# ---------------------------------------------------------------------------------- notes and plan history

def test_notes_are_added_with_author_and_listed_newest_first(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada")
    first = clinician_client.post(f"/api/patients/{user.id}/notes", json={"body": "  Knee sore after arms raises.  "})
    assert first.status_code == 201
    assert first.json() == {"id": first.json()["id"], "body": "Knee sore after arms raises.",
                            "createdAt": "2026-11-23T15:00:00+00:00", "author": {"id": str(clinician.id), "firstName": "Lee"}}
    clock["now"] = NOW + timedelta(days=1)
    clinician_client.post(f"/api/patients/{user.id}/notes", json={"body": "Called: knee fine now."})
    notes = clinician_client.get(f"/api/patients/{user.id}/notes").json()
    assert [n["body"] for n in notes] == ["Called: knee fine now.", "Knee sore after arms raises."]
    assert [n["body"] for n in clinician_client.get(f"/api/patients/{user.id}").json()["notes"]] == [
        "Called: knee fine now.", "Knee sore after arms raises."]


@pytest.mark.parametrize("body", [{"body": ""}, {"body": "   "}, {"body": "x" * 2001}, {}])
def test_note_validation(clinician_client, clinician, db, clock, body):
    user = make_patient(db, clinician, "Ada")
    response = clinician_client.post(f"/api/patients/{user.id}/notes", json=body)
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"


def test_notes_cannot_be_edited_or_deleted(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada")
    note = clinician_client.post(f"/api/patients/{user.id}/notes", json={"body": "First"}).json()
    assert clinician_client.put(f"/api/patients/{user.id}/notes", json={"body": "x"}).status_code == 404
    assert clinician_client.delete(f"/api/patients/{user.id}/notes").status_code == 404
    assert clinician_client.get(f"/api/patients/{user.id}/notes").json()[0]["id"] == note["id"]


def test_plan_changes_are_recorded(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada")
    assert clinician_client.get(f"/api/patients/{user.id}/plan/history").json() == []
    clinician_client.put(f"/api/patients/{user.id}/plan", json={"items": [
        {"exerciseId": "arm_abduction", "target": {"reps": 12}, "minutes": 3}]})
    clock["now"] = NOW + timedelta(hours=1)
    later = (TODAY + timedelta(days=7)).isoformat()
    clinician_client.put(f"/api/patients/{user.id}/plan", json={"startDate": later, "items": []})
    history = clinician_client.get(f"/api/patients/{user.id}/plan/history").json()
    assert [(h["startDate"], h["items"]) for h in history] == [
        (later, []), ("2026-11-23", [{"exerciseId": "arm_abduction", "target": {"reps": 12}, "minutes": 3, "sets": 1}])]
    assert history[1]["author"] == {"id": str(clinician.id), "firstName": "Lee"}
    assert history[1]["createdAt"] == "2026-11-23T15:00:00+00:00"
    assert len(clinician_client.get(f"/api/patients/{user.id}").json()["planHistory"]) == 2


def test_a_refused_plan_change_is_not_recorded(clinician_client, clinician, db, clock):
    user = make_patient(db, clinician, "Ada")
    assert clinician_client.put(f"/api/patients/{user.id}/plan", json={"items": [], "startDate": "2026-01-01"}).status_code == 400
    assert clinician_client.get(f"/api/patients/{user.id}/plan/history").json() == []


def test_notes_and_history_are_limited_to_own_patients(app, clinician_client, clinician, db, bearer, clock, patient_client):
    other = make_clinician(db, "Other", "sub-other-clinician")
    db.add(other)
    db.flush()
    theirs = make_patient(db, other, "Theirs")
    for method, path, body in [("get", "notes", None), ("post", "notes", {"body": "hi"}), ("get", "plan/history", None)]:
        call = getattr(clinician_client, method)
        response = call(f"/api/patients/{theirs.id}/{path}", **({"json": body} if body else {}))
        assert response.status_code == 404
    mine = make_patient(db, clinician, "Mine")
    assert patient_client.get(f"/api/patients/{mine.id}/notes").status_code == 403
    assert patient_client.post(f"/api/patients/{mine.id}/notes", json={"body": "hi"}).status_code == 403
    assert db.scalars(select(models.ClinicianNote)).all() == []


# --------------------------------------------------------------------------------------------------- trends

def test_week_over_week_trend(clinician_client, clinician, db, clock):
    up = make_patient(db, clinician, "Up")
    down = make_patient(db, clinician, "Down")
    steady = make_patient(db, clinician, "Steady")
    for day in range(7, 14):  # the week before: Up did one a day, Down and Steady both every day
        done(db, up, items(db, up)[0], NOW - timedelta(days=day))
        for user in (down, steady):
            for item in items(db, user):
                done(db, user, item, NOW - timedelta(days=day))
    for day in range(7):  # this week: Up and Steady everything, Down one a day
        for user in (up, steady):
            for item in items(db, user):
                done(db, user, item, NOW - timedelta(days=day))
        done(db, down, items(db, down)[0], NOW - timedelta(days=day))
    body = clinician_client.get("/api/patients").json()
    by_name = {p["firstName"]: p for p in body["patients"]}
    assert {name: p["trend"] for name, p in by_name.items()} == {"Up": "up", "Down": "down", "Steady": "steady"}
    assert by_name["Up"]["previous7Days"] == {"planned": 14, "done": 7, "adherence": 0.5}
    assert by_name["Up"]["last7Days"]["adherence"] == 1.0


def test_no_trend_without_two_weeks_to_compare(clinician_client, clinician, db, clock):
    fresh = make_patient(db, clinician, "Fresh")
    for item in items(db, fresh):
        item.start_date = TODAY - timedelta(days=2)
    db.commit()
    listed = clinician_client.get("/api/patients").json()["patients"][0]
    assert listed["previous7Days"]["adherence"] is None and listed["trend"] is None
    assert clinician_client.get(f"/api/patients/{fresh.id}").json()["asOf"] == "2026-11-23T15:00:00+00:00"
