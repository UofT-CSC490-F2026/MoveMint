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


def test_add_clinician(db, env):
    result = handler({"command": "add-clinician", "firstName": "Kim", "cognitoSub": "sub-kim"}, environ=env)
    assert result["ok"] is True
    user = db.scalar(select(models.User).where(models.User.cognito_sub == "sub-kim"))
    assert user.role == "clinician" and str(user.id) == result["userId"]
    assert handler({"command": "add-clinician", "firstName": "Kim"}, environ=env)["ok"] is False


def test_add_clinician_refuses_a_patients_sub(db, patient, env):
    result = handler({"command": "add-clinician", "firstName": "X", "cognitoSub": patient.cognito_sub}, environ=env)
    assert result["ok"] is False and "patient" in result["error"]


def test_seed_needs_allow_seed(db, env):
    assert handler({"command": "seed"}, environ=env)["ok"] is False
    assert handler({"command": "seed"}, environ={**env, "ALLOW_SEED": "true"})["ok"] is True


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
