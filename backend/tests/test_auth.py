import json
import time

import pytest

from backend.app.auth import Auth, AuthError, TokenVerifier
from backend.app.config import Settings
from backend.app.dev_auth import DEV_CLIENT_ID, DEV_ISSUER, dev_jwks, issue_token


@pytest.fixture
def verifier(dev_keys):
    return TokenVerifier(DEV_ISSUER, DEV_CLIENT_ID, jwks=dev_jwks(dev_keys))


def test_valid_token(verifier, dev_keys):
    claims = verifier.verify(issue_token(dev_keys, "sub-1", groups=["patient"]))
    assert claims["sub"] == "sub-1" and claims["cognito:groups"] == ["patient"]


@pytest.mark.parametrize("options, code", [
    ({"now": time.time() - 7200}, "expired"),
    ({"token_use": "id"}, "invalid_token"),
    ({"client_id": "another-app"}, "invalid_token"),
    ({"issuer": "https://cognito-idp.ca-central-1.amazonaws.com/other-pool"}, "invalid_token"),
], ids=["expired", "id-token", "other-client", "other-issuer"])
def test_rejected_tokens(verifier, dev_keys, options, code):
    with pytest.raises(AuthError) as error:
        verifier.verify(issue_token(dev_keys, "sub-1", **options))
    assert error.value.code == code


def test_token_signed_by_another_key(verifier, tmp_path):
    with pytest.raises(AuthError):
        verifier.verify(issue_token(tmp_path, "sub-1"))


def test_unsigned_token_rejected(verifier):
    import jwt
    forged = jwt.encode({"sub": "x", "iss": DEV_ISSUER, "client_id": DEV_CLIENT_ID, "token_use": "access",
                         "exp": int(time.time()) + 60}, key=None, algorithm="none")
    with pytest.raises(AuthError):
        verifier.verify(forged)


def test_cognito_mode_uses_bundled_keys(dev_keys, tmp_path):
    """Real Cognito tokens are checked the same way, against the pool's issuer and keys."""
    jwks_file = tmp_path / "jwks.json"
    jwks_file.write_text(json.dumps(dev_jwks(dev_keys)))
    settings = Settings(database_url="sqlite://", frontend_config=None, auth_mode="cognito",
                        cognito_region="ca-central-1", cognito_user_pool_id="ca-central-1_Abc",
                        cognito_app_client_id="client123", cognito_jwks_file=jwks_file)
    verifier = Auth(settings).verifier
    issuer = "https://cognito-idp.ca-central-1.amazonaws.com/ca-central-1_Abc"
    assert verifier.verify(issue_token(dev_keys, "sub-1", issuer=issuer, client_id="client123"))["sub"] == "sub-1"
    with pytest.raises(AuthError):  # a dev token is not a Cognito token
        verifier.verify(issue_token(dev_keys, "sub-1"))


def test_cognito_mode_without_settings_explains_itself(client, app, bearer):
    app.state.auth = Auth(Settings(database_url="sqlite://", frontend_config=None))
    response = client.get("/api/me", headers=bearer("sub-1"))
    assert response.status_code == 500
    assert response.json()["code"] == "auth_not_configured"
    assert "COGNITO_USER_POOL_ID" in response.json()["error"]


def test_auth_mode_defaults_to_cognito():
    assert Settings.from_env({}).auth_mode == "cognito"
    assert Settings.from_env({"AUTH_MODE": "dev"}).auth_mode == "dev"
    with pytest.raises(ValueError):
        Settings.from_env({"AUTH_MODE": "off"})


@pytest.mark.parametrize("header", ["", "Bearer ", "Basic abc", "Bearer not-a-jwt"])
def test_me_needs_a_valid_token(client, header):
    response = client.get("/api/me", headers={"Authorization": header} if header else {})
    assert response.status_code == 401
    assert response.json()["code"] in ("signed_out", "invalid_token")
    assert response.headers["www-authenticate"].startswith("Bearer")


def test_expired_session_tells_the_frontend(client, bearer, patient):
    response = client.get("/api/me", headers=bearer(patient.cognito_sub, now=time.time() - 7200))
    assert response.status_code == 401
    assert response.json()["code"] == "expired"


def test_me(patient_client, clinician_client, patient):
    me = patient_client.get("/api/me").json()
    assert me == {"id": str(patient.id), "role": "patient", "first_name": "Ada",
                  "display": {"textSize": None, "contrast": None, "captions": None, "skeleton": None, "outline": None},
                  "smsEnabled": False}  # NOTIFY_SMS is off unless turned on
    assert "participant_id" not in me
    assert clinician_client.get("/api/me").json()["role"] == "clinician"


def test_unknown_account_must_sign_up(client, bearer):
    response = client.get("/api/me", headers=bearer("sub-new"))
    assert response.status_code == 403
    assert response.json()["code"] == "not_registered"
