"""Text size and colours saved on the account, for patients and clinicians."""

import pytest


def test_saved_on_the_account_and_in_me(patient_client):
    assert patient_client.get("/api/me").json()["display"] == {"textSize": None, "contrast": None}
    saved = patient_client.put("/api/me/display", json={"textSize": "largest"})
    assert saved.json() == {"textSize": "largest", "contrast": None}
    assert patient_client.put("/api/me/display", json={"contrast": "high"}).json() == {"textSize": "largest",
                                                                                       "contrast": "high"}
    assert patient_client.get("/api/me").json()["display"] == {"textSize": "largest", "contrast": "high"}
    # null = back to "not chosen": colours follow the device again
    assert patient_client.put("/api/me/display", json={"contrast": None}).json()["contrast"] is None


def test_clinicians_too(clinician_client):
    assert clinician_client.put("/api/me/display", json={"textSize": "large"}).json()["textSize"] == "large"
    assert clinician_client.get("/api/me/display").json() == {"textSize": "large", "contrast": None}


@pytest.mark.parametrize("body", [{"textSize": "huge"}, {"contrast": "dark"}, {"fontSize": 20}])
def test_only_known_choices(patient_client, body):
    assert patient_client.put("/api/me/display", json=body).status_code == 422


def test_needs_sign_in(client):
    assert client.put("/api/me/display", json={"textSize": "large"}).status_code == 401
