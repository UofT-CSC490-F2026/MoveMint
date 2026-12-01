"""Free accounts: sign-up without a code, the self-check's starter plan, heuristic-only coaching, unwell
alerts with no care team, training consent, and joining a clinician later with a code."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app import baselines, exercises, models
from backend.app.core import clock as app_clock
from backend.app.baselines import coaching_references

from .conftest import clinic_of

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)  # 10:00 a.m. in Toronto, Monday
CAN_STAND = {"red_flags": False, "fallen_last_year": False, "uses_walking_aid": False, "stands_without_hands": True}


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)


def sign_up(client, bearer, sub="sub-free", **answers):
    return client.post("/api/patients/self", headers=bearer(sub), json={
        "first_name": "June", "birth_year": 1950, "timezone": "America/Toronto",
        "self_check": {**CAN_STAND, **answers}, "training_consent": False})


@pytest.fixture
def june(client, bearer, db):
    """A free account that answered no to every worry. Returns (client signed in as June, her User)."""
    assert sign_up(client, bearer).status_code == 201
    user = db.scalar(select(models.User).where(models.User.cognito_sub == "sub-free"))
    return TestClient(client.app, headers=bearer("sub-free")), user


def test_signs_up_without_a_code_with_no_care_team(client, bearer, db):
    response = sign_up(client, bearer)
    assert response.status_code == 201, response.text
    assert response.json() | {"id": None} == {
        "id": None, "role": "patient", "first_name": "June", "tier": "free", "trainingConsent": False,
        "display": {"textSize": None, "contrast": None, "captions": None, "skeleton": None, "outline": None}}
    user = db.scalar(select(models.User).where(models.User.cognito_sub == "sub-free"))
    patient = db.get(models.Patient, user.id)
    assert (patient.tier, patient.clinician_id, patient.timezone) == ("free", None, "America/Toronto")
    assert patient.self_check == CAN_STAND
    assert db.scalars(select(models.CareTeamMember).where(models.CareTeamMember.patient_id == user.id)).all() == []
    me = client.get("/api/me", headers=bearer("sub-free")).json()
    assert me["tier"] == "free" and me["trainingConsent"] is False


def test_the_starter_plan_is_ready_to_do_at_home(june):
    client, _ = june
    plan = client.get("/api/today").json()["plan"]
    assert [(i["exerciseId"], i["position"], i["target"], i["status"]) for i in plan] == [
        ("arm_abduction", "standing", {"reps": 8}, "next"),
        ("side_leg_raise", "standing_with_support", {"reps": 8}, "later"),
        ("sit_to_stand", None, {"reps": 8}, "later"),
    ]
    saved = client.post("/api/results", json={
        "exerciseId": "arm_abduction", "kind": "reps", "mode": "manual", "target": {"reps": 8},
        "sides": [{"side": "left", "reps": 8, "seconds": 0}, {"side": "right", "reps": 8, "seconds": 0}],
        "stoppedEarly": False, "startedAt": "2026-11-23T14:55:00Z", "endedAt": "2026-11-23T14:58:00Z",
        "feeling": "just_right", "planIndex": 0})
    assert saved.status_code == 201, saved.text
    assert saved.json()["plan"][0]["status"] == "done"


@pytest.mark.parametrize("answers", [{"fallen_last_year": True}, {"uses_walking_aid": True},
                                     {"stands_without_hands": False}])
def test_any_worry_about_balance_means_support_and_lower_targets(client, bearer, db, answers):
    assert sign_up(client, bearer, **answers).status_code == 201
    plan = client.get("/api/today", headers=bearer("sub-free")).json()["plan"]
    # No sit to stand: its only instructions are for standing up unaided, which they said isn't safe for them.
    assert [(i["exerciseId"], i["position"], i["target"]) for i in plan] == [
        ("arm_abduction", "seated", {"reps": 5}),  # tap-to-count: the camera doesn't follow seated arm raises
        ("side_leg_raise", "standing_with_support", {"reps": 5}),
    ]
    # Nothing in their plan tells them to stand up from a chair unaided.
    for item in plan:
        exercise = exercises.EXERCISES[item["exerciseId"]]
        text = exercise.get("instructionsByPosition", {}).get(item["position"]) or exercise["instructions"]
        assert "Stand up" not in text, item["exerciseId"]


def test_a_red_flag_means_no_account(client, bearer, db):
    response = sign_up(client, bearer, red_flags=True)
    assert response.status_code == 422 and response.json()["code"] == "see_doctor_first"
    assert db.scalar(select(models.User).where(models.User.cognito_sub == "sub-free")) is None


def test_signs_up_once_and_never_as_a_clinician(client, bearer, june):
    response = sign_up(client, bearer)
    assert response.status_code == 409 and response.json()["code"] == "already_registered"
    clinician = client.post("/api/patients/self", headers=bearer("sub-other", groups=["clinician"]), json={
        "first_name": "Lee", "birth_year": 1980, "self_check": CAN_STAND})
    assert clinician.status_code == 403 and clinician.json()["code"] == "wrong_role"


def test_coaching_is_heuristic_only_for_free_accounts(june, db, patient):
    _, user = june
    assert coaching_references(db, user) == []
    db.add(models.Patient(user_id=patient.id))  # with a care team, nothing approved yet: home references
    db.commit()
    assert coaching_references(db, patient) is None


def test_after_joining_coaching_uses_the_clinicians_approved_baselines(june, db, monkeypatch):
    _, user = june
    db.get(models.Patient, user.id).tier = "care_team"
    db.commit()
    assert coaching_references(db, user) == []  # joined, nothing approved yet: still heuristic only
    monkeypatch.setattr(baselines, "pipeline_baseline_sessions", lambda *_: (["clinic-1"], []))
    assert coaching_references(db, user) == ["clinic-1"]


def test_feeling_unwell_tells_the_emergency_contact_only(june, app):
    client, _ = june

    class Sender:
        mode, sms_enabled, sent = "fake", False, []

        def send(self, alert):
            self.sent.append(alert.recipient)
            return "sent"

    app.state.sender = Sender()
    client.put("/api/me/emergency-contact", json={"name": "Daniel", "phone": "416-555-0142", "relationship": "Son",
                                                  "email": "daniel@example.com", "notifyWhenUnwell": True})
    response = client.post("/api/alerts/unwell", json={"exerciseId": "sit_to_stand"})
    assert response.status_code == 201, response.text
    assert [a["to"] for a in response.json()["alerts"]] == ["emergency_contact"]
    assert app.state.sender.sent == ["emergency_contact"]


def test_training_consent_can_be_given_and_taken_back(june, db):
    client, user = june
    assert client.put("/api/me/training-consent", json={"trainingConsent": True}).json()["trainingConsent"] is True
    assert db.get(models.Patient, user.id).training_consent is True
    assert client.put("/api/me/training-consent", json={"trainingConsent": False}).json()["trainingConsent"] is False
    actions = db.scalars(select(models.AuditEvent.detail).where(models.AuditEvent.action == "training_consent.changed"))
    assert list(actions) == [{"trainingConsent": True}, {"trainingConsent": False}]


def test_joining_a_clinician_keeps_the_starter_plan_unlocked(june, db, clinician, bearer):
    client, user = june
    db.add(models.ReferralCode(code="ABCD2345", clinician_id=clinician.id, clinic_id=clinic_of(db, clinician),
                               expires_at=datetime.now(timezone.utc) + timedelta(days=7)))  # codes use the real clock
    db.commit()
    response = client.post("/api/me/referral-code", json={"referral_code": "ABCD2345"})
    assert response.status_code == 200, response.text
    assert response.json()["tier"] == "care_team"
    db.expire_all()
    assert db.get(models.Patient, user.id).clinician_id == clinician.id
    plan = client.get("/api/today").json()["plan"]
    assert [i["status"] for i in plan] == ["next", "later", "later"]
    # Still heuristic only: nobody has checked her home recordings, so they aren't references either.
    assert coaching_references(db, user) == []
    lee = TestClient(client.app, headers=bearer("sub-lee"))
    history = lee.get(f"/api/patients/{user.id}/plan/history").json()
    assert [(c["author"], c["starter"]) for c in history] == [(None, True)]


def test_sign_ups_are_limited_per_address(client, bearer):
    from backend.app.ratelimit import SlidingWindow

    client.app.state.signup_limit = SlidingWindow(2, 3600)
    assert [sign_up(client, bearer, sub=f"sub-{n}").status_code for n in range(2)] == [201, 201]
    third = sign_up(client, bearer, sub="sub-3")
    assert third.status_code == 429 and third.json()["code"] == "too_many_signups"


def test_refused_sign_ups_dont_count_against_the_limit(client, bearer):
    from backend.app.ratelimit import SlidingWindow

    client.app.state.signup_limit = SlidingWindow(1, 3600)
    assert sign_up(client, bearer, sub="sub-1", red_flags=True).status_code == 422
    assert sign_up(client, bearer, sub="sub-1").status_code == 201
    assert sign_up(client, bearer, sub="sub-1").status_code == 409  # already set up, not 429


def test_the_limit_counts_by_the_address_cloudfront_saw():
    from types import SimpleNamespace

    from backend.app.ratelimit import SlidingWindow, client_address, rate_key

    def request(secret, forwarded):
        app = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(origin_secret=secret)))
        return SimpleNamespace(app=app, headers={"x-forwarded-for": forwarded}, client=SimpleNamespace(host="10.0.0.5"))

    # CloudFront appends the viewer's address last; earlier entries are whatever the client sent.
    assert client_address(request("secret", "1.2.3.4, 203.0.113.9")) == "203.0.113.9"
    assert client_address(request(None, "1.2.3.4")) == "10.0.0.5"  # local: not behind CloudFront
    # IPv6 by /64, so rotating within one's own network doesn't get around it.
    assert rate_key("2001:db8:1:2::a") == rate_key("2001:db8:1:2:ffff::b") == "2001:db8:1:2::/64"
    assert rate_key("2001:db8:1:3::a") != rate_key("2001:db8:1:2::a")
    assert (rate_key("203.0.113.9"), rate_key("::ffff:203.0.113.9"), rate_key("unknown")) == (
        "203.0.113.9", "203.0.113.9", "unknown")

    now = [0.0]
    window = SlidingWindow(2, 3600, clock=lambda: now[0])
    assert [window.allow("a"), window.allow("a"), window.allow("a"), window.allow("b")] == [True, True, False, True]
    now[0] = 3600.0  # an hour after the first two: they no longer count
    assert window.allow("a") is True


@pytest.mark.parametrize("share", [True, False])
def test_start_fresh_hides_history_from_before_joining(june, db, clinician, bearer, share, monkeypatch):
    client, user = june
    result = {"exerciseId": "arm_abduction", "kind": "reps", "mode": "manual", "target": {"reps": 8},
              "sides": [{"side": "left", "reps": 8, "seconds": 0}, {"side": "right", "reps": 8, "seconds": 0}],
              "stoppedEarly": False, "startedAt": "2026-11-23T14:55:00Z", "endedAt": "2026-11-23T14:58:00Z",
              "feeling": "just_right", "planIndex": 0}
    assert client.post("/api/results", json=result).status_code == 201  # Monday, before joining
    assert client.post("/api/alerts/unwell", json={"exerciseId": "sit_to_stand"}).status_code == 201
    later = NOW + timedelta(days=1)
    monkeypatch.setattr(app_clock, "utcnow", lambda: later)
    db.add(models.ReferralCode(code="ABCD2345", clinician_id=clinician.id, clinic_id=clinic_of(db, clinician),
                               expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    db.commit()
    joined = client.post("/api/me/referral-code", json={"referral_code": "ABCD2345", "share_history": share})
    assert joined.status_code == 200, joined.text
    lee = TestClient(client.app, headers=bearer("sub-lee"))
    detail = lee.get(f"/api/patients/{user.id}").json()
    assert (len(detail["recentResults"]), len(detail["unwellReports"])) == ((1, 1) if share else (0, 0))
    assert sum(day["done"] for day in detail["progress"]["days"]) == (1 if share else 0)
    assert (detail["progress"]["lastActivityAt"] is not None) is share
    # The audit log too: nothing from before joining (results saved, unwell report, starter plan, consent).
    before = {"unwell.reported", "plan.starter"}
    seen = {event["action"] for event in lee.get(f"/api/patients/{user.id}/audit").json()}
    assert "code.redeemed" in seen
    assert bool(seen & before) is share
    # Her own view keeps everything.
    assert len(client.get("/api/me/progress").json()["byExercise"]) == 1
    assert before & {event["action"] for event in client.get("/api/me/audit").json()}
    event = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "code.redeemed"))
    assert event.detail["shareHistory"] is share


def test_start_fresh_hides_earlier_the_same_day_but_counts_it_as_done(june, db, clinician, bearer, monkeypatch):
    client, user = june
    result = {"exerciseId": "arm_abduction", "kind": "reps", "mode": "manual", "target": {"reps": 8},
              "sides": [{"side": "left", "reps": 8, "seconds": 0}, {"side": "right", "reps": 8, "seconds": 0}],
              "stoppedEarly": False, "startedAt": "2026-11-23T14:55:00Z", "endedAt": "2026-11-23T14:58:00Z",
              "feeling": "just_right", "planIndex": 0}
    assert client.post("/api/results", json=result).status_code == 201  # 10 a.m.
    assert client.post("/api/alerts/unwell", json={"exerciseId": "sit_to_stand"}).status_code == 201
    later = NOW + timedelta(hours=5)  # 3 p.m. the same day
    monkeypatch.setattr(app_clock, "utcnow", lambda: later)
    db.add(models.ReferralCode(code="ABCD2345", clinician_id=clinician.id, clinic_id=clinic_of(db, clinician),
                               expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    db.commit()
    joined = client.post("/api/me/referral-code", json={"referral_code": "ABCD2345", "share_history": False})
    assert joined.status_code == 200, joined.text
    lee = TestClient(client.app, headers=bearer("sub-lee"))
    detail = lee.get(f"/api/patients/{user.id}").json()
    assert (len(detail["recentResults"]), len(detail["unwellReports"])) == (0, 0)
    assert detail["progress"]["byExercise"] == [] and detail["progress"]["lastActivityAt"] is None
    assert sum(day["unwell"] for day in detail["progress"]["days"]) == 0
    # Today's plan counts what she did this morning, so it isn't shown as missed.
    today = detail["progress"]["days"][-1]
    assert today["date"] == "2026-11-23" and today["done"] == 1
    seen = {event["action"] for event in lee.get(f"/api/patients/{user.id}/audit").json()}
    assert "code.redeemed" in seen and not seen & {"unwell.reported", "plan.starter"}
