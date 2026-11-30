from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from data_pipeline.adapters.frontend import ID_PATTERN
from backend.app.accounts import CODE_ALPHABET, CODE_LENGTH
from .conftest import make_clinician, clinic_of
from backend.app.admin import ADD_CLINICIAN_GONE, main as admin_main
from backend.app.models import ReferralCode, User
from backend.app.seed import CLINICIAN_SUB, DEMO_CODE, MARGARET_SUB, seed


@pytest.fixture
def code(db, clinician):
    row = ReferralCode(code="ABCD2345", clinician_id=clinician.id, clinic_id=clinic_of(db, clinician),
                       expires_at=datetime.now(timezone.utc) + timedelta(days=7))
    db.add(row)
    db.commit()
    return row


def sign_up(client, bearer, sub="sub-new", code="ABCD2345", name="Grace", **token):
    return client.post("/api/patients", json={"referral_code": code, "first_name": name, "birth_year": 1948},
                       headers=bearer(sub, **token))


def test_sign_up_with_code(client, bearer, code, db, clinician):
    response = sign_up(client, bearer, code="abcd-2345", name="  Grace ")
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "patient" and response.json()["first_name"] == "Grace"
    user = db.scalar(select(User).where(User.cognito_sub == "sub-new"))
    assert ID_PATTERN.fullmatch(user.participant_id) and user.participant_id != "sub-new"
    db.refresh(code)
    assert code.patient_id == user.id and code.redeemed_at is not None
    assert client.get("/api/me", headers=bearer("sub-new")).json()["first_name"] == "Grace"


def test_code_works_once(client, bearer, code):
    assert sign_up(client, bearer, sub="sub-1").status_code == 201
    response = sign_up(client, bearer, sub="sub-2")
    assert response.status_code == 400 and response.json()["code"] == "code_used"


def test_account_signs_up_once(client, bearer, code, db, clinician):
    assert sign_up(client, bearer).status_code == 201
    db.add(ReferralCode(code="WXYZ2345", clinician_id=clinician.id, clinic_id=clinic_of(db, clinician),
                        expires_at=datetime.now(timezone.utc) + timedelta(days=7)))
    db.commit()
    response = sign_up(client, bearer, code="WXYZ2345")
    assert response.status_code == 409 and response.json()["code"] == "already_registered"


@pytest.mark.parametrize("value, error", [("NOPE9999", "invalid_code"), ("OLD23456", "code_expired")])
def test_bad_codes(client, bearer, db, clinician, value, error):
    db.add(ReferralCode(code="OLD23456", clinician_id=clinician.id, clinic_id=clinic_of(db, clinician),
                        expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
    db.commit()
    response = sign_up(client, bearer, code=value)
    assert response.status_code == 400 and response.json()["code"] == error
    assert db.scalar(select(User).where(User.cognito_sub == "sub-new")) is None


def test_sign_up_needs_a_token_and_a_name(client, bearer, code):
    assert client.post("/api/patients", json={"referral_code": "ABCD2345", "first_name": "G", "birth_year": 1948}).status_code == 401
    response = sign_up(client, bearer, name="   ")
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"


def test_clinician_accounts_cannot_use_patient_codes(client, bearer, code):
    response = sign_up(client, bearer, groups=["clinician"])
    assert response.status_code == 403


def test_clinician_creates_lists_and_expires_codes(clinician_client, client, bearer):
    created = clinician_client.post("/api/referral-codes", json={"days_valid": 3})
    assert created.status_code == 201
    value = created.json()["code"]
    assert len(value) == CODE_LENGTH and set(value) <= set(CODE_ALPHABET)
    assert created.json()["status"] == "active"
    assert clinician_client.post("/api/referral-codes").json()["status"] == "active"  # default 14 days
    listed = clinician_client.get("/api/referral-codes").json()
    assert {c["code"] for c in listed} >= {value} and len(listed) == 2

    expired = clinician_client.post(f"/api/referral-codes/{value.lower()}/expire")
    assert expired.status_code == 200 and expired.json()["status"] == "expired"
    assert sign_up(client, bearer, code=value).json()["code"] == "code_expired"


def test_redeemed_code_shows_the_patient(clinician_client, client, bearer):
    value = clinician_client.post("/api/referral-codes").json()["code"]
    assert sign_up(client, bearer, code=value, name="Grace").status_code == 201
    listed = clinician_client.get("/api/referral-codes").json()
    assert listed[0]["status"] == "redeemed" and listed[0]["patient"]["first_name"] == "Grace"
    assert clinician_client.post(f"/api/referral-codes/{value}/expire").status_code == 409


def test_codes_are_private_to_their_clinician(app, clinician_client, bearer, db):
    value = clinician_client.post("/api/referral-codes").json()["code"]
    make_clinician(db, "Other", "sub-other")
    db.commit()
    from fastapi.testclient import TestClient
    other = TestClient(app, headers=bearer("sub-other"))
    assert other.get("/api/referral-codes").json() == []
    assert other.post(f"/api/referral-codes/{value}/expire").status_code == 404


def test_patients_cannot_manage_codes(patient_client):
    assert patient_client.post("/api/referral-codes").status_code == 403
    assert patient_client.get("/api/referral-codes").json()["code"] == "wrong_role"


@pytest.mark.parametrize("days", [0, 91])
def test_code_lifetime_is_bounded(clinician_client, days):
    assert clinician_client.post("/api/referral-codes", json={"days_valid": days}).status_code == 422


def test_seed_gives_dev_accounts_and_a_code(db, client, bearer):
    seed(db)
    seed(db)
    assert client.get("/api/me", headers=bearer(MARGARET_SUB)).json()["first_name"] == "Margaret"
    assert client.get("/api/me", headers=bearer(CLINICIAN_SUB)).json()["role"] == "clinician"
    assert sign_up(client, bearer, code=DEMO_CODE).status_code == 201


def test_seed_builds_one_demo_clinic(db, client, bearer):
    """Lee heads it and treats Margaret; Sam has Walter; Priya has Ruth and view-only access to Margaret."""
    from backend.app.seed import DEMO_CLINIC, PRIYA_SUB, SAM_SUB

    seed(db)
    seed(db)  # safe to run again: nothing doubles

    def listed(sub):
        answer = client.get("/api/patients", headers=bearer(sub))
        return {p["firstName"]: p["myAccess"] for p in answer.json()["patients"]}

    assert listed(CLINICIAN_SUB) == {"Margaret": "full", "Walter": "head", "Ruth": "head"}
    assert listed(SAM_SUB) == {"Walter": "full"}
    assert listed(PRIYA_SUB) == {"Margaret": "view", "Ruth": "full"}
    clinic = client.get("/api/clinic", headers=bearer(CLINICIAN_SUB)).json()
    assert clinic["name"] == DEMO_CLINIC and clinic["myRole"] == "head"
    members = client.get("/api/clinic/members", headers=bearer(CLINICIAN_SUB)).json()
    assert [(m["firstName"], m["role"]) for m in members] == [("Lee", "head"), ("Priya", "clinician"),
                                                               ("Sam", "clinician")]
    invites = client.get("/api/clinic/invites", headers=bearer(CLINICIAN_SUB)).json()
    assert [(i["firstName"], i["status"]) for i in invites] == [("Jordan", "open")]
    assert db.get(ReferralCode, DEMO_CODE).clinician_id == db.scalar(
        select(User.id).where(User.cognito_sub == CLINICIAN_SUB))


def test_seed_backfills_margaret_from_step_2(db):
    db.add(User(role="patient", first_name="Margaret", participant_id="pmarg00000000000"))
    db.commit()
    assert seed(db).cognito_sub == MARGARET_SUB


def test_admin_add_clinician_is_gone():
    """It made clinicians with no clinic; the old flags are accepted so the message is what they see."""
    with pytest.raises(SystemExit, match="create-clinic"):
        admin_main(["add-clinician", "--first-name", "Kim", "--cognito-sub", "sub-kim"])
    assert "create-clinic" in ADD_CLINICIAN_GONE
