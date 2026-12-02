"""Admin upkeep of who is in MoveMint: inventory, seed-users (demo accounts people can sign in as) and
remove-user (users_admin.py, through migrate.py)."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from backend.app import models
from backend.app.migrate import handler
from backend.app.sessions import SessionProcessor
from backend.app.users_admin import inventory, relink_users, remove_user, seed_users

from .conftest import TEST_DATABASE_URL

NOW = datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc)
SPEC = {"clinic": "Demo clinic", "users": [
    {"sub": "sub-pat", "email": "pat+demo@x.example", "firstName": "Pat", "role": "patient",
     "clinician": "kim@x.example", "resultsDays": 3},
    {"sub": "sub-lee", "email": "lee@x.example", "firstName": "Lee", "role": "head"},
    {"sub": "sub-kim", "email": "kim@x.example", "firstName": "Kim", "role": "clinician"},
]}


@pytest.fixture
def env():
    return {"DATABASE_URL": TEST_DATABASE_URL}


def by_name(result):
    return {u["firstName"]: u for u in result["users"]}


def test_seed_users_makes_sign_in_ready_accounts_and_is_safe_to_repeat(db):
    result = seed_users(db, SPEC, now=NOW)
    assert sorted(result["added"]) == ["Kim", "Lee", "Pat"] and result["skipped"] == []
    users = by_name(inventory(db))
    assert users["Lee"]["clinicRole"] == "head" and users["Kim"]["clinicRole"] == "clinician"
    assert users["Kim"]["mainClinicianOf"] == 1  # Pat named Kim, though listed first
    pat = users["Pat"]
    assert pat["canSignIn"] and pat["clinic"] == "Demo clinic" and pat["mainClinicianId"] == users["Kim"]["id"]
    assert (pat["planItems"], pat["baselines"], pat["results"]) == (3, 3, 9)  # 3 exercises x 3 days
    again = seed_users(db, SPEC, now=NOW)
    assert again["added"] == [] and sorted(again["skipped"]) == ["Kim", "Lee", "Pat"]
    assert len(inventory(db)["users"]) == 3


def test_seed_users_refuses_a_bad_spec(db):
    with pytest.raises(ValueError, match="role"):
        seed_users(db, {"clinic": "C", "users": [{"sub": "s", "firstName": "A", "role": "admin"}]})
    with pytest.raises(ValueError, match="add a head first"):
        seed_users(db, {"clinic": "C", "users": [{"sub": "s", "firstName": "A", "role": "patient"}]})


def test_remove_user_deletes_a_patient_and_unlinks_a_clinician(db, data_dirs):
    seed_users(db, SPEC, now=NOW)
    processor = SessionProcessor(data_dirs, analysis=False)
    with pytest.raises(ValueError, match="main clinician of 1"):
        remove_user(db, "sub-kim", processor)
    assert remove_user(db, "sub-pat", processor) == {"removed": "patient", "firstName": "Pat"}
    assert db.scalar(select(models.User).where(models.User.first_name == "Pat")) is None
    assert db.scalar(select(models.ExerciseResult)) is None
    assert remove_user(db, "sub-kim", processor) == {"removed": "clinician", "firstName": "Kim"}
    kim = by_name(inventory(db))["Kim"]
    assert kim["removed"] and kim["cognitoSub"] is None and not kim["canSignIn"]
    with pytest.raises(ValueError, match="only head"):
        remove_user(db, "sub-lee", processor)
    with pytest.raises(ValueError, match="No MoveMint user"):
        remove_user(db, "sub-nobody", processor)


def test_relink_users_moves_each_user_to_their_new_login(db):
    seed_users(db, SPEC, now=NOW)
    result = relink_users(db, {"users": [{"oldSub": "sub-pat", "newSub": "new-pat"},
                                         {"oldSub": "sub-lee", "newSub": "sub-kim"},  # swaps: two steps
                                         {"oldSub": "sub-kim", "newSub": "sub-lee"},
                                         {"oldSub": "sub-gone", "newSub": "new-gone"}]})
    assert result == {"relinked": 3, "notFound": ["sub-gone"], "notInExport": []}
    subs = {u["firstName"]: u["cognitoSub"] for u in inventory(db)["users"]}
    assert subs == {"Pat": "new-pat", "Lee": "sub-kim", "Kim": "sub-lee"}
    assert by_name(inventory(db))["Pat"]["results"] == 9  # their data comes with them


def test_relink_users_lists_users_the_export_missed(db):
    seed_users(db, SPEC, now=NOW)
    result = relink_users(db, {"users": [{"oldSub": "sub-pat", "newSub": "new-pat"}]})
    assert result["notInExport"] == ["sub-kim", "sub-lee"]


def test_relink_users_refuses_a_shared_or_taken_login_and_changes_nothing(db):
    seed_users(db, SPEC, now=NOW)
    with pytest.raises(ValueError, match="share one login"):
        relink_users(db, {"users": [{"oldSub": "sub-pat", "newSub": "x"}, {"oldSub": "sub-lee", "newSub": "x"}]})
    with pytest.raises(ValueError, match="sub-kim"):  # Kim keeps sub-kim, so Pat can't take it
        relink_users(db, {"users": [{"oldSub": "sub-pat", "newSub": "sub-kim"}]})
    with pytest.raises(ValueError, match="oldSub"):
        relink_users(db, {"users": [{"oldSub": "sub-pat"}]})
    with pytest.raises(ValueError, match="oldSub"):
        relink_users(db, {})
    assert by_name(inventory(db))["Pat"]["cognitoSub"] == "sub-pat"


def test_the_commands_through_migrate(db, env, tmp_path):
    env = {**env, "FRONTEND_LANDING_URI": str(tmp_path / "landing"), "FRONTEND_SILVER_URI": str(tmp_path / "silver"),
           "FRONTEND_GOLD_URI": str(tmp_path / "gold"), "FRONTEND_CONFIG": "none"}
    assert handler({"command": "seed-users", **SPEC}, environ=env)["ok"]
    listed = handler({"command": "inventory"}, environ=env)
    assert listed["ok"] and [c["name"] for c in listed["clinics"]] == ["Demo clinic"]
    relinked = handler({"command": "relink-users", "users": [{"oldSub": "sub-pat", "newSub": "new-pat"}]}, environ=env)
    assert relinked["ok"] and relinked["relinked"] == 1
    taken = handler({"command": "relink-users", "users": [{"oldSub": "sub-kim", "newSub": "sub-lee"}]}, environ=env)
    assert taken["ok"] is False and "sub-lee" in taken["error"]
    assert handler({"command": "remove-user", "cognitoSub": "new-pat"}, environ=env)["removed"] == "patient"
    refused = handler({"command": "remove-user", "cognitoSub": "sub-lee"}, environ=env)
    assert refused["ok"] is False and "only head" in refused["error"]
