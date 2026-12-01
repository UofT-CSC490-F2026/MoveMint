"""The clinic's team and patients' care teams (clinic_api.py). The clinic: Hana (head), Lee and Sam
(clinicians). Ada's care team is Lee (main) and Sam (view only); Cy's is Lee alone."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.core import clock as app_clock
from backend.app.notify import retry_alerts

from .conftest import make_clinician
from .test_access import make_patient
from .test_alerts import FakeSender

NOW = datetime(2026, 11, 23, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def world(db, clinician):
    sam = make_clinician(db, "Sam", "sub-sam")
    hana = make_clinician(db, "Hana", "sub-hana", role="head")
    ada = make_patient(db, "Ada", (clinician, "full"), (sam, "view"))
    cy = make_patient(db, "Cy", (clinician, "full"))
    return {"lee": clinician, "sam": sam, "hana": hana, "ada": ada, "cy": cy}


@pytest.fixture
def as_(app, bearer):
    return lambda person: TestClient(app, headers=bearer(person.cognito_sub))


def team(db, patient):
    rows = db.scalars(select(models.CareTeamMember).where(models.CareTeamMember.patient_id == patient.id))
    return {row.clinician_id: (row.access, row.is_main) for row in rows}


def actions(db):
    return [e.action for e in db.scalars(select(models.AuditEvent).order_by(models.AuditEvent.id))]


# --------------------------------------------------------------------------------------------- the clinic

def test_everyone_sees_their_clinic_and_role(world, as_):
    assert as_(world["lee"]).get("/api/clinic").json()["myRole"] == "clinician"
    clinic = as_(world["hana"]).get("/api/clinic").json()
    assert clinic["name"] == "Test clinic" and clinic["myRole"] == "head"


def test_heads_see_the_team_with_their_patient_counts(world, as_):
    members = as_(world["hana"]).get("/api/clinic/members").json()
    assert [(m["firstName"], m["role"], m["mainPatients"], m["totalPatients"]) for m in members] == [
        ("Hana", "head", 0, 0), ("Lee", "clinician", 2, 2), ("Sam", "clinician", 0, 1)]
    assert as_(world["lee"]).get("/api/clinic/members").json()["code"] == "not_head"


def test_a_head_changes_roles_but_never_leaves_the_clinic_without_one(world, as_, db):
    hana = as_(world["hana"])
    assert hana.patch(f"/api/clinic/members/{world['hana'].id}", json={"role": "clinician"}).json()["code"] == "last_head"
    assert hana.patch(f"/api/clinic/members/{world['lee'].id}", json={"role": "head"}).json()["role"] == "head"
    assert hana.patch(f"/api/clinic/members/{world['hana'].id}", json={"role": "clinician"}).status_code == 200
    assert "clinician.role_changed" in actions(db)


def test_people_in_another_clinic_dont_exist_here(world, as_, db):
    other = models.Clinic(name="Other clinic")
    db.add(other)
    db.flush()
    bo = make_clinician(db, "Bo", "sub-bo", clinic=other)
    hana = as_(world["hana"])
    assert hana.patch(f"/api/clinic/members/{bo.id}", json={"role": "head"}).status_code == 404
    assert hana.post(f"/api/clinic/members/{bo.id}/remove", json={}).status_code == 404


# ------------------------------------------------------------------------------------------------ removing

def test_removal_needs_a_new_main_clinician_for_each_patient(world, as_):
    answer = as_(world["hana"]).post(f"/api/clinic/members/{world['lee'].id}/remove", json={})
    assert answer.status_code == 400 and answer.json()["code"] == "reassign_needed"
    assert set(answer.json()["patientIds"]) == {str(world["ada"].id), str(world["cy"].id)}


def test_reassigning_to_the_person_leaving_or_someone_outside_is_refused(world, as_, db):
    hana = as_(world["hana"])
    leaving = hana.post(f"/api/clinic/members/{world['lee'].id}/remove",
                        json={"reassign": {str(world["ada"].id): str(world["lee"].id),
                                           str(world["cy"].id): str(world["sam"].id)}})
    assert leaving.json()["code"] == "unknown_clinician"
    stranger = models.User(role="clinician", first_name="Zed")
    db.add(stranger)
    db.commit()
    outside = hana.post(f"/api/clinic/members/{world['lee'].id}/remove",
                        json={"reassign": {str(world["ada"].id): str(stranger.id),
                                           str(world["cy"].id): str(world["sam"].id)}})
    assert outside.json()["code"] == "unknown_clinician"


def test_removing_a_clinician_hands_over_their_patients_and_closes_what_they_left_open(world, as_, db, bearer, app):
    lee = as_(world["lee"])
    code = lee.post("/api/referral-codes", json={}).json()["code"]
    lee_invite = models.ClinicianInvite(clinic_id=db.scalar(select(models.ClinicMember.clinic_id).where(
        models.ClinicMember.user_id == world["hana"].id)), first_name="Pat", email="pat@clinic.example",
        role="clinician", invited_by=world["lee"].id, expires_at=datetime.now(timezone.utc) + timedelta(days=7))
    db.add(lee_invite)
    db.commit()

    removed = as_(world["hana"]).post(f"/api/clinic/members/{world['lee'].id}/remove", json={"reassign": {
        str(world["ada"].id): str(world["sam"].id), str(world["cy"].id): str(world["hana"].id)}})
    assert removed.status_code == 200, removed.text
    assert removed.json()["codesExpired"] == 1 and removed.json()["invitesCancelled"] == 1

    assert team(db, world["ada"]) == {world["sam"].id: ("full", True)}  # Sam was view only: now main, full
    assert team(db, world["cy"]) == {world["hana"].id: ("full", True)}
    ada = db.get(models.Patient, world["ada"].id)
    db.refresh(ada)
    assert ada.clinician_id == world["sam"].id
    assert lee.get("/api/patients").json()["code"] == "no_clinic"
    db.refresh(lee_invite)
    assert lee_invite.cancelled_at is not None and lee_invite.email is None
    row = db.get(models.ReferralCode, code)
    db.refresh(row)
    assert row.expires_at <= datetime.now(timezone.utc)
    member = db.scalar(select(models.ClinicMember).where(models.ClinicMember.user_id == world["lee"].id))
    assert member.removed_at is not None  # kept, so Lee's notes still say who wrote them
    assert {"care_team.main_changed", "clinician.removed"} <= set(actions(db))


def test_the_last_head_cant_be_removed(world, as_):
    answer = as_(world["hana"]).post(f"/api/clinic/members/{world['hana'].id}/remove", json={})
    assert answer.status_code == 409 and answer.json()["code"] == "last_head"


# ------------------------------------------------------------------------------------------------ care teams

def test_the_care_team_lists_the_main_clinician_first(world, as_):
    listed = as_(world["sam"]).get(f"/api/patients/{world['ada'].id}/care-team").json()
    assert [(m["firstName"], m["access"], m["isMain"]) for m in listed] == [("Lee", "full", True),
                                                                          ("Sam", "view", False)]


def test_a_head_sets_the_whole_care_team(world, as_, db):
    ada = world["ada"]
    new_team = [{"clinicianId": str(world["sam"].id), "access": "full", "isMain": True},
                {"clinicianId": str(world["lee"].id), "access": "view"}]
    answer = as_(world["hana"]).put(f"/api/patients/{ada.id}/care-team", json=new_team)
    assert answer.status_code == 200, answer.text
    assert team(db, ada) == {world["sam"].id: ("full", True), world["lee"].id: ("view", False)}
    patient = db.get(models.Patient, ada.id)
    db.refresh(patient)
    assert patient.clinician_id == world["sam"].id
    events = db.scalars(select(models.AuditEvent).where(models.AuditEvent.patient_id == ada.id))
    assert {"care_team.main_changed", "care_team.access_changed"} <= {e.action for e in events}


@pytest.mark.parametrize("body,code", [
    ([], "invalid_care_team"),
    ([{"clinicianId": "LEE", "access": "full"}], "one_main_needed"),
    ([{"clinicianId": "LEE", "access": "view", "isMain": True}], "main_needs_full_access"),
    ([{"clinicianId": "LEE", "access": "full", "isMain": True}, {"clinicianId": "LEE", "access": "view"}],
     "invalid_care_team"),
    ([{"clinicianId": "LEE", "access": "full", "isMain": True}, {"clinicianId": "SAM", "access": "full",
                                                                  "isMain": True}], "one_main_needed"),
    ([{"clinicianId": "STRANGER", "access": "full", "isMain": True}], "unknown_clinician"),
])
def test_care_team_rules(world, as_, db, body, code):
    stranger = models.User(role="clinician", first_name="Zed")
    db.add(stranger)
    db.commit()
    ids = {"LEE": world["lee"].id, "SAM": world["sam"].id, "STRANGER": stranger.id}
    body = [{**m, "clinicianId": str(ids[m["clinicianId"]])} for m in body]
    answer = as_(world["hana"]).put(f"/api/patients/{world['ada'].id}/care-team", json=body)
    assert answer.status_code == 400 and answer.json()["code"] == code
    assert team(db, world["ada"]) == {world["lee"].id: ("full", True), world["sam"].id: ("view", False)}


def test_a_head_joins_the_care_team_and_can_then_change_the_plan(world, as_, db):
    hana = as_(world["hana"])
    assert hana.put(f"/api/patients/{world['cy'].id}/plan", json={"items": []}).status_code == 403
    joined = hana.post(f"/api/patients/{world['cy'].id}/care-team/me")
    assert [(m["firstName"], m["access"], m["isMain"]) for m in joined.json()] == [("Lee", "full", True),
                                                                                 ("Hana", "full", False)]
    assert hana.put(f"/api/patients/{world['cy'].id}/plan", json={"items": []}).status_code == 200


def test_care_team_changes_show_in_the_patients_own_history(world, as_, app, bearer):
    as_(world["hana"]).post(f"/api/patients/{world['ada'].id}/care-team/me")
    history = TestClient(app, headers=bearer(world["ada"].cognito_sub)).get("/api/me/audit").json()
    assert any(e["action"] == "care_team.added" and e["actor"]["firstName"] == "Hana" for e in history)


# ---------------------------------------------------------------------------------------------------- alerts

def test_unwell_alerts_and_their_retries_go_to_the_main_clinician_at_the_time(world, as_, app, bearer, db,
                                                                               monkeypatch):
    monkeypatch.setattr(app_clock, "utcnow", lambda: NOW)
    world["lee"].alert_email, world["sam"].alert_email = "lee@clinic.example", "sam@clinic.example"
    db.commit()
    app.state.sender = FakeSender(fail=True)
    ada = TestClient(app, headers=bearer(world["ada"].cognito_sub))
    assert ada.post("/api/alerts/unwell", json={"exerciseId": "sit_to_stand"}).status_code in (200, 201)

    as_(world["hana"]).put(f"/api/patients/{world['ada'].id}/care-team", json=[
        {"clinicianId": str(world["sam"].id), "access": "full", "isMain": True}])
    working = FakeSender()
    assert retry_alerts(db, working, NOW + timedelta(minutes=5)) == 1
    assert [to for _, to, _, _ in working.sent] == ["sam@clinic.example"]

    app.state.sender = FakeSender()
    ada.post("/api/alerts/unwell", json={"exerciseId": "arm_abduction"})
    assert [to for _, to, _, _ in app.state.sender.sent] == ["sam@clinic.example"]


def test_patients_see_their_care_team_by_first_name(world, as_):
    team = as_(world["ada"]).get("/api/me/care-team").json()
    assert team == [{"firstName": "Lee", "isMain": True}, {"firstName": "Sam", "isMain": False}]
    assert as_(world["lee"]).get("/api/me/care-team").status_code == 403


def test_the_detail_names_the_main_clinician(world, as_):
    detail = as_(world["sam"]).get(f"/api/patients/{world['ada'].id}").json()
    assert detail["mainClinician"] == {"id": str(world["lee"].id), "firstName": "Lee"}
