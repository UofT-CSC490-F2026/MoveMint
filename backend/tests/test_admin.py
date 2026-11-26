"""Admin: turning off a clinician's authenticator app when they lose their phone (Cognito is stubbed)."""

from dataclasses import replace

import pytest
from sqlalchemy import select

from backend.app import admin, migrate, models
from backend.app.admin import reset_mfa
from backend.app.config import Settings


class FakeCognito:
    def __init__(self, users=({"Username": "lee@clinic.ca"},)):
        self.users = list(users)
        self.calls = []

    def list_users(self, **kwargs):
        self.calls.append(("list_users", kwargs))
        return {"Users": self.users}

    def admin_set_user_mfa_preference(self, **kwargs):
        self.calls.append(("admin_set_user_mfa_preference", kwargs))

    def admin_user_global_sign_out(self, **kwargs):
        self.calls.append(("admin_user_global_sign_out", kwargs))


@pytest.fixture
def pool(settings):
    return replace(settings, cognito_region="ca-central-1", cognito_user_pool_id="ca-central-1_POOL")


def test_turns_the_app_off_signs_them_out_and_is_audited(db, clinician, pool):
    cognito = FakeCognito()
    assert reset_mfa(db, pool, clinician.cognito_sub, client=cognito).id == clinician.id
    assert cognito.calls == [
        ("list_users", {"UserPoolId": "ca-central-1_POOL", "Filter": f'sub = "{clinician.cognito_sub}"', "Limit": 1}),
        ("admin_set_user_mfa_preference", {"UserPoolId": "ca-central-1_POOL", "Username": "lee@clinic.ca",
                                           "SoftwareTokenMfaSettings": {"Enabled": False, "PreferredMfa": False}}),
        ("admin_user_global_sign_out", {"UserPoolId": "ca-central-1_POOL", "Username": "lee@clinic.ca"}),
    ]
    event = db.scalar(select(models.AuditEvent).where(models.AuditEvent.action == "clinician.mfa_reset"))
    assert event.actor_role == "system" and event.detail == {"clinicianId": str(clinician.id)}


def test_never_a_patient_or_a_stranger(db, patient, pool):
    cognito = FakeCognito()
    for sub in (patient.cognito_sub, "sub-nobody"):
        with pytest.raises(SystemExit, match="isn't a clinician"):
            reset_mfa(db, pool, sub, client=cognito)
    assert cognito.calls == []


def test_says_what_is_missing(db, clinician, settings, pool):
    with pytest.raises(SystemExit, match="COGNITO_USER_POOL_ID"):
        reset_mfa(db, replace(settings, cognito_user_pool_id=None), clinician.cognito_sub, client=FakeCognito())
    with pytest.raises(SystemExit, match="No Cognito user"):
        reset_mfa(db, pool, clinician.cognito_sub, client=FakeCognito(users=[]))


def test_from_the_lambda_handler(db, clinician, monkeypatch, settings):
    cognito = FakeCognito()
    monkeypatch.setattr(admin, "cognito_client", lambda _settings: cognito)
    env = {"DATABASE_URL": settings.database_url, "COGNITO_REGION": "ca-central-1",
           "COGNITO_USER_POOL_ID": "ca-central-1_POOL", "AUTH_MODE": "dev"}
    result = migrate.handler({"command": "reset-mfa", "cognitoSub": clinician.cognito_sub}, environ=env)
    assert result == {"ok": True, "command": "reset-mfa", "userId": str(clinician.id)}
    assert migrate.handler({"command": "reset-mfa"}, environ=env)["error"] == "cognitoSub is required"
    assert "isn't a clinician" in migrate.handler({"command": "reset-mfa", "cognitoSub": "sub-x"}, environ=env)["error"]
