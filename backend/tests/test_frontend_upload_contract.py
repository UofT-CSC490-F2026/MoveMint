"""The session upload the app really sends passes the pipeline's contract (validate_payload, run on every
upload in sessions.py). The files are written by frontend/test/uploadContract.test.js, which fails when
the app's upload changes shape, so a change to either side is caught by one of the two tests."""

import json
from pathlib import Path

import pytest

from data_pipeline.adapters.frontend import validate_payload

CONTRACT = Path(__file__).resolve().parents[2] / "frontend" / "test" / "__contract__"
UPLOADS = sorted(CONTRACT.glob("upload-*.json"))


def test_the_app_has_contract_files():
    assert UPLOADS, f"no upload-*.json in {CONTRACT}; run npx vitest run test/uploadContract.test.js in frontend/"


@pytest.mark.parametrize("path", UPLOADS, ids=lambda path: path.stem)
def test_the_app_upload_passes_the_pipeline_contract(path):
    validate_payload(json.loads(path.read_text(encoding="utf-8")))
