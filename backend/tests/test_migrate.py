import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.migrate import ALEMBIC_INI, handler

from .conftest import TEST_DATABASE_URL, migrate


@pytest.fixture
def env():
    return {"DATABASE_URL": TEST_DATABASE_URL}


def head_revision():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    return ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()


def test_upgrade_and_current(engine, env):
    head = head_revision()
    migrate(engine, "base")
    result = handler({"command": "upgrade"}, environ=env)
    assert result == {"ok": True, "command": "upgrade", "from": None, "revision": head}
    assert handler({}, environ=env)["from"] == head  # upgrade is the default, and repeatable
    assert handler({"command": "current"}, environ=env) == {"ok": True, "command": "current", "revision": head}


def test_add_clinician_is_gone(db, env):
    result = handler({"command": "add-clinician", "firstName": "Kim", "cognitoSub": "sub-kim"}, environ=env)
    assert result["ok"] is False and "create-clinic" in result["error"]
    assert db.scalar(select(models.User).where(models.User.cognito_sub == "sub-kim")) is None


def test_create_clinic_invites_its_first_head(db, env, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="movemint.notify"):
        result = handler({"command": "create-clinic", "name": "Maple Street Physio", "headFirstName": "Lee",
                          "headEmail": "Lee@Clinic.example"}, environ={**env, "NOTIFY_MODE": "log"})
    assert result["ok"] is True and result["delivery"] == "logged", result
    clinic = db.get(models.Clinic, uuid.UUID(result["clinicId"]))
    invite = db.get(models.ClinicianInvite, uuid.UUID(result["inviteId"]))
    assert clinic.name == "Maple Street Physio"
    assert (invite.clinic_id, invite.role, invite.email, invite.invited_by) == (clinic.id, "head", "lee@clinic.example",
                                                                                 None)
    assert "MoveMint set up Maple Street Physio for you" in caplog.text
    assert [c["name"] for c in handler({"command": "list-clinics"}, environ=env)["clinics"]] == ["Maple Street Physio"]


def test_the_head_accepts_and_can_invite_their_clinicians(app, db, env, bearer, make_token):
    from .test_invites import FakeSender, id_token

    handler({"command": "create-clinic", "name": "Birch", "headFirstName": "Lee", "headEmail": "lee@birch.example"},
            environ=env)
    lee = TestClient(app, headers={**bearer("sub-lee-new"), **id_token(make_token, "sub-lee-new", "lee@birch.example")})
    found = lee.get("/api/me/clinician-invite").json()
    assert found["clinicName"] == "Birch" and found["role"] == "head" and found["invitedByFirstName"] is None
    assert lee.post("/api/me/clinician-invite/accept").status_code == 201
    app.state.sender = FakeSender()
    assert lee.post("/api/clinic/invites", json={"firstName": "Sam", "email": "sam@birch.example"}).status_code == 201


def test_invite_head_for_a_clinic_left_without_one(db, env):
    clinic_id = handler({"command": "create-clinic", "name": "Birch", "headFirstName": "Lee",
                         "headEmail": "lee@birch.example"}, environ=env)["clinicId"]
    again = handler({"command": "invite-head", "clinicId": clinic_id, "firstName": "Lee",
                     "email": "lee@birch.example"}, environ=env)
    assert again["ok"] is False and "open invitation" in again["error"]
    result = handler({"command": "invite-head", "clinicId": clinic_id, "firstName": "Sam",
                      "email": "sam@birch.example"}, environ=env)
    assert result["ok"] is True
    assert db.get(models.ClinicianInvite, uuid.UUID(result["inviteId"])).role == "head"


@pytest.mark.parametrize("event,words", [
    ({"command": "create-clinic", "name": "", "headFirstName": "Lee", "headEmail": "lee@birch.example"}, "clinic name"),
    ({"command": "create-clinic", "name": "Birch", "headFirstName": "Lee", "headEmail": "nope"}, "email address"),
    ({"command": "invite-head", "clinicId": "not-an-id", "firstName": "Sam", "email": "sam@birch.example"}, "No clinic"),
])
def test_clinic_commands_say_what_is_wrong(db, env, event, words):
    result = handler(event, environ=env)
    assert result["ok"] is False and words in result["error"]
    assert db.scalars(select(models.Clinic)).all() == []


def test_real_invitations_need_the_app_address(db, env):
    result = handler({"command": "create-clinic", "name": "Birch", "headFirstName": "Lee",
                      "headEmail": "lee@birch.example"},
                     environ={**env, "NOTIFY_MODE": "aws", "NOTIFY_FROM_EMAIL": "hi@movemint.example"})
    assert result["ok"] is False and "APP_URL" in result["error"]


def test_seed_needs_allow_seed(db, env):
    assert handler({"command": "seed"}, environ=env)["ok"] is False
    assert handler({"command": "seed"}, environ={**env, "ALLOW_SEED": "true"})["ok"] is True


def test_seed_demo_adds_fictional_patients_to_a_real_clinic(app, db, env, bearer, make_token):
    from .test_invites import id_token

    clinic_id = handler({"command": "create-clinic", "name": "Birch", "headFirstName": "Lee",
                         "headEmail": "lee@birch.example"}, environ=env)["clinicId"]
    assert "hasn't accepted" in handler({"command": "seed-demo", "clinicId": clinic_id}, environ=env)["error"]
    lee = TestClient(app, headers={**bearer("sub-lee"), **id_token(make_token, "sub-lee", "lee@birch.example")})
    assert lee.post("/api/me/clinician-invite/accept").status_code == 201

    result = handler({"command": "seed-demo", "clinicId": clinic_id}, environ=env)
    assert result == {"ok": True, "command": "seed-demo", "careTeamOf": "Lee", "added": ["Margaret", "Walter", "Ruth"]}
    assert handler({"command": "seed-demo", "clinicId": clinic_id}, environ=env)["added"] == []  # repeatable
    assert handler({"command": "seed-demo", "clinicId": "nope"}, environ=env)["ok"] is False

    patients = lee.get("/api/patients").json()
    patients = patients["patients"] if isinstance(patients, dict) else patients
    assert sorted(p["firstName"] for p in patients) == ["Margaret", "Ruth", "Walter"]
    detail = lee.get(f"/api/patients/{patients[0]['id']}").json()
    assert detail["recentResults"] and detail["progress"]


def test_unknown_command(env):
    assert handler({"command": "drop-everything"}, environ=env) == {
        "ok": False, "command": "drop-everything", "error": "unknown command"}


# -------------------------------------------------------------------------------------------- origin secret

def test_origin_secret_blocks_requests_that_skip_cloudfront(settings, engine):
    from dataclasses import replace
    app = create_app(replace(settings, origin_secret="s3cret"), engine=engine)
    client = TestClient(app)
    blocked = client.get("/api/health")
    assert blocked.status_code == 403 and blocked.json() == {"error": "Forbidden", "code": "forbidden_origin"}
    assert client.get("/api/health", headers={"X-Origin-Secret": "wrong"}).status_code == 403
    assert client.get("/api/health", headers={"X-Origin-Secret": "s3cret"}).json() == {"ok": True}


def test_no_origin_secret_by_default():
    assert Settings.from_env({}).origin_secret is None
    assert Settings.from_env({"ORIGIN_SECRET": "x"}).origin_secret == "x"


def test_command_line_runs_the_same_commands(engine, env, capsys):
    from backend.app.migrate import main
    with pytest.raises(SystemExit) as done:
        main(["current"], environ=env)
    assert done.value.code == 0
    assert '"command": "current"' in capsys.readouterr().out
    with pytest.raises(SystemExit) as done:
        main(["no-such-command"], environ=env)
    assert done.value.code == 1
