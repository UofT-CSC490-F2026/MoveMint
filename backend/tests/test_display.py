"""Text size, colours and words on screen saved on the account, for patients and clinicians."""

import pytest


def test_saved_on_the_account_and_in_me(patient_client):
    assert patient_client.get("/api/me").json()["display"] == {"textSize": None, "contrast": None,
                                                               "captions": None, "skeleton": None, "outline": None}
    saved = patient_client.put("/api/me/display", json={"textSize": "largest"})
    assert saved.json() == {"textSize": "largest", "contrast": None, "captions": None, "skeleton": None, "outline": None}
    assert patient_client.put("/api/me/display", json={"contrast": "high"}).json() == {
        "textSize": "largest", "contrast": "high", "captions": None, "skeleton": None, "outline": None}
    assert patient_client.get("/api/me").json()["display"] == {"textSize": "largest", "contrast": "high",
                                                               "captions": None, "skeleton": None, "outline": None}
    # null = back to "not chosen": colours follow the device again
    assert patient_client.put("/api/me/display", json={"contrast": None}).json()["contrast"] is None


def test_clinicians_too(clinician_client):
    assert clinician_client.put("/api/me/display", json={"textSize": "large"}).json()["textSize"] == "large"
    assert clinician_client.get("/api/me/display").json() == {"textSize": "large", "contrast": None,
                                                              "captions": None, "skeleton": None, "outline": None}


@pytest.mark.parametrize("captions", [True, False, None])
def test_captions(patient_client, captions):
    patient_client.put("/api/me/display", json={"textSize": "large"})
    saved = patient_client.put("/api/me/display", json={"captions": captions}).json()
    assert saved == {"textSize": "large", "contrast": None, "captions": captions, "skeleton": None,
                     "outline": None}  # other choices kept
    assert patient_client.get("/api/me").json()["display"]["captions"] is captions


@pytest.mark.parametrize("layout", ["side", "big", "mirror"])
def test_old_camera_layout_is_accepted_and_ignored(patient_client, layout):
    """Older apps still send the layout they had; there is one camera view now."""
    saved = patient_client.put("/api/me/display", json={"cameraLayout": layout, "textSize": "large"})
    assert saved.status_code == 200
    assert saved.json() == {"textSize": "large", "contrast": None, "captions": None, "skeleton": None, "outline": None}


@pytest.mark.parametrize("body", [{"textSize": "huge"}, {"contrast": "dark"}, {"fontSize": 20},
                                  {"cameraLayout": "fullscreen"}, {"captions": "sometimes"}])
def test_only_known_choices(patient_client, body):
    assert patient_client.put("/api/me/display", json=body).status_code == 422


def test_needs_sign_in(client):
    assert client.put("/api/me/display", json={"textSize": "large"}).status_code == 401


def test_skeleton_and_outline_are_separate_and_shown_until_chosen(patient_client):
    display = patient_client.get("/api/me").json()["display"]
    assert (display["skeleton"], display["outline"]) == (None, None)
    saved = patient_client.put("/api/me/display", json={"skeleton": False}).json()
    assert (saved["skeleton"], saved["outline"]) == (False, None)
    saved = patient_client.put("/api/me/display", json={"outline": False, "skeleton": True}).json()
    assert (saved["skeleton"], saved["outline"]) == (True, False)
