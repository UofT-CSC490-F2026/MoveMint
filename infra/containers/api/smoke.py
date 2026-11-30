"""Run inside the built image before it is pushed: the app imports, the model and heuristics load,
and the health route answers. Needs no database or network."""

import os

from backend.app.coaching import load_analysis
from backend.app.main import app
import boto3  # noqa: F401  email and texts go through SES/SNS (notify.py)

analysis = load_analysis(os.environ["FORM_MODEL_PATH"])
assert analysis is not None, "form analysis dependencies are missing"
assert analysis.error is None and analysis.model is not None, analysis.error
assert analysis.heuristics is not None, "FORM_FEEDBACK_MODE=heuristic is expected on the host"
health = next(route.endpoint for route in app.routes if getattr(route, "path", None) == "/api/health")
assert health() == {"ok": True}, health()
print("smoke ok:", analysis.settings()["status"], getattr(analysis.model, "model_input_version", None))
