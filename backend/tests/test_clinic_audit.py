"""Every clinic and care-team change is in the audit log: who did it, to whose record, with ids only.

The clinic: Hana (head), Lee and Sam (clinicians). Ada's care team is Lee (main) and Sam (view only).
"""

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.audit import ACTIONS

from .conftest import make_clinician
from .test_access import make_patient
from .test_invites import FakeSender, id_token

# Recorded by admin commands (build step 8), not by an endpoint.
ADMIN_ONLY = {"clinic.created"}


@pytest.fixture
def world(db, clinician, app):
    app.state.sender = FakeSender()
    sam = make_clinician(db, "Sam", "sub-sam")
    hana = make_clinician(db, "Hana", "sub-hana", role="head")
    ada = make_patient(db, "Ada", (clinician, "full"), (sam, "view"))
    return {"lee": clinician, "sam": sam, "hana": hana, "ada": ada}


def _client(app, bearer, person):
    return TestClient(app, headers=bearer(person.cognito_sub))


def _invite(hana):
    return hana.post("/api/clinic/invites", json={"firstName": "Pat", "email": "pat@clinic.example"}).json()["id"]


def do_invited(w, hana, **_):
    _invite(hana)


def do_invite_resent(w, hana, **_):
    hana.post(f"/api/clinic/invites/{_invite(hana)}/resend")


def do_invite_cancelled(w, hana, **_):
    hana.delete(f"/api/clinic/invites/{_invite(hana)}")


def do_joined(w, hana, app, bearer, make_token, **_):
    _invite(hana)
    pat = TestClient(app, headers={**bearer("sub-pat"), **id_token(make_token, "sub-pat", "pat@clinic.example")})
    assert pat.post("/api/me/clinician-invite/accept").status_code == 201


def do_role_changed(w, hana, **_):
    hana.patch(f"/api/clinic/members/{w['sam'].id}", json={"role": "head"})


def do_removed(w, hana, **_):
    assert hana.post(f"/api/clinic/members/{w['sam'].id}/remove", json={}).status_code == 200


def do_added(w, hana, **_):
    hana.post(f"/api/patients/{w['ada'].id}/care-team/me")


def do_team_removed(w, hana, **_):
    hana.put(f"/api/patients/{w['ada'].id}/care-team",
             json=[{"clinicianId": str(w["lee"].id), "access": "full", "isMain": True}])


def do_access_changed(w, hana, **_):
    hana.put(f"/api/patients/{w['ada'].id}/care-team",
             json=[{"clinicianId": str(w["lee"].id), "access": "full", "isMain": True},
                   {"clinicianId": str(w["sam"].id), "access": "full"}])


def do_main_changed(w, hana, **_):
    hana.put(f"/api/patients/{w['ada'].id}/care-team",
             json=[{"clinicianId": str(w["sam"].id), "access": "full", "isMain": True}])


# action -> (what does it, who the actor is, whether it's about Ada's record)
CASES = {
    "clinician.invited": (do_invited, "hana", False),
    "clinician.invite_resent": (do_invite_resent, "hana", False),
    "clinician.invite_cancelled": (do_invite_cancelled, "hana", False),
    "clinician.joined": (do_joined, "pat", False),
    "clinician.role_changed": (do_role_changed, "hana", False),
    "clinician.removed": (do_removed, "hana", False),
    "care_team.added": (do_added, "hana", True),
    "care_team.removed": (do_team_removed, "hana", True),
    "care_team.access_changed": (do_access_changed, "hana", True),
    "care_team.main_changed": (do_main_changed, "hana", True),
}


def test_every_clinic_action_is_covered():
    family = {a for a in ACTIONS if a.startswith(("clinic.", "care_team."))
              or a.startswith("clinician.") and a not in ("clinician.added", "clinician.mfa_reset")}
    assert family - ADMIN_ONLY == set(CASES)


@pytest.mark.parametrize("action", sorted(CASES))
def test_each_change_is_recorded_with_ids_only(action, world, app, bearer, make_token, db):
    do, actor, about_ada = CASES[action]
    do(world, _client(app, bearer, world["hana"]), app=app, bearer=bearer, make_token=make_token)
    events = list(db.scalars(select(models.AuditEvent).where(models.AuditEvent.action == action)))
    assert events, f"{action} wasn't recorded"
    expected_actor = (world[actor].id if actor in world else
                      db.scalar(select(models.User.id).where(models.User.cognito_sub == f"sub-{actor}")))
    for event in events:
        assert event.actor_id == expected_actor and event.actor_role == "clinician"
        assert event.patient_id == (world["ada"].id if about_ada else None)
        assert "@" not in str(event.detail)  # ids and small facts, never an email address


def test_the_patient_reads_care_team_changes_in_plain_words(world, app, bearer):
    do_main_changed(world, _client(app, bearer, world["hana"]))
    history = _client(app, bearer, world["ada"]).get("/api/me/audit").json()
    assert "Changed the main clinician" in {e["what"] for e in history}
