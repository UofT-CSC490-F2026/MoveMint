"""Who reaches which patient (access.py): care teams, view-only access, heads, other clinics, removed members.

The clinic for these tests: Lee (clinician, from conftest), Sam (clinician) and Hana (head). Another clinic
has its own head, Bo. Ada's care team is Lee (main) and Sam (view only); Cy's is Sam alone.
"""

from datetime import datetime, timezone
import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models

from .conftest import assign, make_clinician

# Every route that takes a patient id, with the access it needs and a body that passes validation, so the
# access check (not the body check) is what answers. test_every_patient_route_is_listed keeps this complete.
ROUTES = [
    ("GET", "/api/patients/{id}", "view", None),
    ("GET", "/api/patients/{id}/notes", "view", None),
    ("GET", "/api/patients/{id}/plan/history", "view", None),
    ("GET", "/api/patients/{id}/baselines", "view", None),
    ("GET", "/api/patients/{id}/baselines/history", "view", None),
    ("GET", "/api/patients/{id}/audit", "view", None),
    ("GET", "/api/patients/{id}/exercise-trends", "view", None),
    ("GET", "/api/patients/{id}/care-team", "view", None),
    ("POST", "/api/patients/{id}/notes", "note", {"body": "Checked in by phone."}),
    ("PUT", "/api/patients/{id}/plan", "edit", {"items": []}),
    ("PUT", "/api/patients/{id}/birth-year", "edit", {"birthYear": 1948}),
    ("POST", "/api/patients/{id}/unwell-reports/1/acknowledge", "edit", None),
    ("POST", "/api/patients/{id}/baselines", "edit", {"exerciseId": "arm_abduction"}),
    ("POST", "/api/patients/{id}/baseline-sessions", "edit", {}),
    ("POST", "/api/patients/{id}/pause", "edit", {}),
    ("POST", "/api/patients/{id}/resume", "edit", None),
    ("POST", "/api/patients/{id}/discharge", "edit", {}),
    ("POST", "/api/patients/{id}/transfer", "edit", {"clinicianId": str(uuid.uuid4())}),
    # Heads of the patient's clinic only, on the care team or not (clinic_api.py).
    ("PUT", "/api/patients/{id}/care-team", "head", []),
    ("POST", "/api/patients/{id}/care-team/me", "head", None),
]


def call(client, method, path, patient_id, body):
    return client.request(method, path.format(id=patient_id), json=body)


def make_patient(db, name, *team):
    """A patient whose care team is `team`: (clinician, access) pairs, the first one main."""
    user = models.User(role="patient", first_name=name, cognito_sub=f"sub-{name.lower()}",
                       participant_id=models.new_participant_id())
    db.add(user)
    db.flush()
    db.add(models.Patient(user_id=user.id, clinician_id=team[0][0].id if team else None))
    db.flush()
    for i, (clinician, access) in enumerate(team):
        assign(db, user.id, clinician.id, access=access, main=i == 0)
    db.commit()
    return user


@pytest.fixture
def world(db, clinician):
    sam = make_clinician(db, "Sam", "sub-sam")
    hana = make_clinician(db, "Hana", "sub-hana", role="head")
    other_clinic = models.Clinic(name="Other clinic")
    db.add(other_clinic)
    db.flush()
    bo = make_clinician(db, "Bo", "sub-bo", role="head", clinic=other_clinic)
    ada = make_patient(db, "Ada", (clinician, "full"), (sam, "view"))
    cy = make_patient(db, "Cy", (sam, "full"))
    return {"lee": clinician, "sam": sam, "hana": hana, "bo": bo, "ada": ada, "cy": cy}


@pytest.fixture
def as_(app, bearer):
    return lambda person: TestClient(app, headers=bearer(person.cognito_sub))


def test_every_patient_route_is_listed(app):
    """A new endpoint that takes a patient id must be added to ROUTES, so the checks below cover it."""
    listed = {(method, path.replace("{id}", "{patient_id}").replace("/1/", "/{report_id}/"))
              for method, path, _, _ in ROUTES}
    actual = {(method.upper(), path) for path, ops in app.openapi()["paths"].items() if "{patient_id}" in path
              for method in ops}
    assert actual == listed


@pytest.mark.parametrize("method,path,need,body", ROUTES)
def test_another_clinic_gets_404_everywhere(world, as_, method, path, need, body):
    response = call(as_(world["bo"]), method, path, world["ada"].id, body)
    assert response.status_code == 404 and response.json()["code"] == "not_found"


@pytest.mark.parametrize("method,path,need,body", ROUTES)
def test_a_clinician_not_on_the_care_team_gets_404(world, as_, method, path, need, body):
    """Lee is in the same clinic as Cy, but not on Cy's care team and not a head."""
    response = call(as_(world["lee"]), method, path, world["cy"].id, body)
    if need == "head":  # refused for not being a head, whoever the patient is
        assert response.status_code == 403 and response.json()["code"] == "not_head"
    else:
        assert response.status_code == 404


@pytest.mark.parametrize("method,path,need,body", ROUTES)
def test_view_only_reads_and_adds_notes_but_changes_nothing(world, as_, method, path, need, body):
    response = call(as_(world["sam"]), method, path, world["ada"].id, body)
    if need == "head":
        assert response.status_code == 403 and response.json()["code"] == "not_head"
    elif need == "edit":
        assert response.status_code == 403 and response.json()["code"] == "view_only"
    else:
        assert response.status_code in (200, 201), response.text


@pytest.mark.parametrize("method,path,need,body", ROUTES)
def test_a_head_sees_every_clinic_patient_but_must_join_the_care_team_to_change_anything(
        world, as_, method, path, need, body):
    response = call(as_(world["hana"]), method, path, world["cy"].id, body)
    if need == "view":
        assert response.status_code == 200, response.text
    elif need == "head":  # allowed; the empty care team in ROUTES is then refused as invalid
        assert response.status_code not in (403, 404), response.text
    else:
        assert response.status_code == 403 and response.json()["code"] == "not_on_care_team"


def test_once_on_the_care_team_the_head_can_change_things(world, as_, db):
    hana = as_(world["hana"])
    assert hana.put(f"/api/patients/{world['cy'].id}/plan", json={"items": []}).status_code == 403
    assign(db, world["cy"].id, world["hana"].id, main=False)
    db.commit()
    assert hana.put(f"/api/patients/{world['cy'].id}/plan", json={"items": []}).status_code == 200
    assert hana.get(f"/api/patients/{world['cy'].id}").json()["myAccess"] == "full"


def test_the_patient_list_is_what_each_person_can_view(world, as_):
    def listed(person):
        return {p["firstName"]: p["myAccess"] for p in as_(person).get("/api/patients").json()["patients"]}

    assert listed(world["lee"]) == {"Ada": "full"}
    assert listed(world["sam"]) == {"Ada": "view", "Cy": "full"}
    assert listed(world["hana"]) == {"Ada": "head", "Cy": "head"}
    assert listed(world["bo"]) == {}
    cy = next(p for p in as_(world["hana"]).get("/api/patients").json()["patients"] if p["firstName"] == "Cy")
    assert cy["mainClinicianId"] == str(world["sam"].id)


def test_the_detail_says_what_the_viewer_may_do(world, as_):
    def access(person, patient):
        return as_(person).get(f"/api/patients/{patient.id}").json()["myAccess"]

    assert access(world["lee"], world["ada"]) == "full"
    assert access(world["sam"], world["ada"]) == "view"
    assert access(world["hana"], world["ada"]) == "head"


def test_a_removed_clinician_loses_access_straight_away(world, as_, db):
    sam = as_(world["sam"])
    assert sam.get(f"/api/patients/{world['cy'].id}").status_code == 200
    member = db.scalar(select(models.ClinicMember).where(models.ClinicMember.user_id == world["sam"].id))
    member.removed_at = datetime.now(timezone.utc)
    db.commit()
    for response in (sam.get("/api/patients"), sam.get(f"/api/patients/{world['cy'].id}"),
                     sam.get("/api/referral-codes")):
        assert response.status_code == 403 and response.json()["code"] == "no_clinic"


def test_a_patient_belongs_to_their_main_clinicians_clinic(world, as_, db):
    """Bo heads another clinic: once Cy's main clinician is in Bo's clinic, Bo sees Cy and Hana doesn't."""
    bo_clinic = db.scalar(select(models.ClinicMember.clinic_id).where(models.ClinicMember.user_id == world["bo"].id))
    member = db.scalar(select(models.ClinicMember).where(models.ClinicMember.user_id == world["sam"].id))
    member.removed_at = datetime.now(timezone.utc)
    db.flush()
    db.add(models.ClinicMember(clinic_id=bo_clinic, user_id=world["sam"].id, role="clinician"))
    db.commit()
    assert as_(world["bo"]).get(f"/api/patients/{world['cy'].id}").status_code == 200
    assert as_(world["hana"]).get(f"/api/patients/{world['cy'].id}").status_code == 404


# ------------------------------------------------------------------------------------------------- transfer

def test_colleagues_are_only_the_same_clinic(world, as_):
    names = [c["firstName"] for c in as_(world["lee"]).get("/api/clinicians").json()]
    assert names == ["Hana", "Sam"]


def test_the_main_clinician_hands_over_and_the_rest_of_the_team_stays(world, as_, db):
    """Lee hands Ada to Hana: Hana becomes main with full access, Lee leaves, Sam keeps view access."""
    ada = world["ada"]
    moved = as_(world["lee"]).post(f"/api/patients/{ada.id}/transfer", json={"clinicianId": str(world["hana"].id)})
    assert moved.status_code == 200, moved.text
    team = {row.clinician_id: (row.access, row.is_main) for row in
            db.scalars(select(models.CareTeamMember).where(models.CareTeamMember.patient_id == ada.id))}
    assert team == {world["hana"].id: ("full", True), world["sam"].id: ("view", False)}
    patient = db.get(models.Patient, ada.id)
    db.refresh(patient)
    assert patient.clinician_id == world["hana"].id
    assert as_(world["lee"]).get(f"/api/patients/{ada.id}").status_code == 404


def test_only_the_main_clinician_hands_over(world, as_, db):
    assign(db, world["ada"].id, world["hana"].id, main=False)  # full access, but not main
    db.commit()
    moved = as_(world["hana"]).post(f"/api/patients/{world['ada'].id}/transfer",
                                    json={"clinicianId": str(world["sam"].id)})
    assert moved.status_code == 403 and moved.json()["code"] == "not_main"


def test_no_handing_over_to_another_clinic(world, as_):
    moved = as_(world["lee"]).post(f"/api/patients/{world['ada'].id}/transfer",
                                   json={"clinicianId": str(world["bo"].id)})
    assert moved.status_code == 400 and moved.json()["code"] == "unknown_clinician"


# ------------------------------------------------------------------------------------------- joining by code

def test_a_patient_joining_by_code_lands_on_the_codes_clinicians_care_team(world, as_, client, bearer, db):
    code = as_(world["sam"]).post("/api/referral-codes", json={}).json()["code"]
    signed_up = TestClient(client.app, headers=bearer("sub-new")).post(
        "/api/patients", json={"referral_code": code, "first_name": "Dee", "birth_year": 1948})
    assert signed_up.status_code == 201, signed_up.text
    dee = db.scalar(select(models.User).where(models.User.cognito_sub == "sub-new"))
    team = [(row.clinician_id, row.access, row.is_main) for row in
            db.scalars(select(models.CareTeamMember).where(models.CareTeamMember.patient_id == dee.id))]
    assert team == [(world["sam"].id, "full", True)]


def test_a_patient_moving_clinics_by_code_leaves_their_old_care_team(world, as_, bearer, client, db):
    """Ada redeems Bo's code: Bo's clinic gets her, and Lee and Sam (and their head) lose access."""
    ada = world["ada"]
    db.get(models.Patient, ada.id).birth_year = 1948
    db.commit()
    code = as_(world["bo"]).post("/api/referral-codes", json={}).json()["code"]
    redeemed = TestClient(client.app, headers=bearer(ada.cognito_sub)).post(
        "/api/me/referral-code", json={"referral_code": code})
    assert redeemed.status_code == 200, redeemed.text
    for person in ("lee", "sam", "hana"):
        assert as_(world[person]).get(f"/api/patients/{ada.id}").status_code == 404
    assert as_(world["bo"]).get(f"/api/patients/{ada.id}").json()["myAccess"] == "full"


def test_codes_and_email_invites_belong_to_their_creators_clinic(world, as_, db, app):
    from .test_invites import FakeSender

    app.state.sender = FakeSender()
    sam = as_(world["sam"])
    plain = sam.post("/api/referral-codes", json={}).json()["code"]
    emailed = sam.post("/api/invites", json={"first_name": "Dee", "email": "dee@example.com"}).json()["code"]
    sam_clinic = db.scalar(select(models.ClinicMember.clinic_id).where(models.ClinicMember.user_id == world["sam"].id))
    assert {db.get(models.ReferralCode, c).clinic_id for c in (plain, emailed)} == {sam_clinic}


def test_a_code_stops_working_once_its_creator_leaves_the_clinic(world, as_, client, bearer, db):
    code = as_(world["sam"]).post("/api/referral-codes", json={}).json()["code"]
    member = db.scalar(select(models.ClinicMember).where(models.ClinicMember.user_id == world["sam"].id))
    member.removed_at = datetime.now(timezone.utc)
    db.commit()
    signed_up = TestClient(client.app, headers=bearer("sub-new")).post(
        "/api/patients", json={"referral_code": code, "first_name": "Dee", "birth_year": 1948})
    assert signed_up.status_code == 400 and signed_up.json()["code"] == "code_expired"
