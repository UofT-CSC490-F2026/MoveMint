"""Run inside the built image before it is pushed: the app imports, every model and the heuristics
load, and the health route answers. Needs no database or network."""

import json
import os

from backend.app.coaching import load_analysis
from backend.app.main import app
import boto3  # noqa: F401  email and texts go through SES/SNS (notify.py)

# A model that fails to load is only a warning in the app, so check each one here.
REQUIRED = {"shoulder_abduction", "side_leg_raise"}

analysis = load_analysis(os.environ["FORM_MODEL_PATH"])
assert analysis is not None, "form analysis dependencies are missing"
assert analysis.error is None and analysis.model is not None, analysis.error
assert analysis.heuristics is not None, "FORM_FEEDBACK_MODE=heuristic is expected on the host"
with open(os.environ["FORM_EXERCISE_MODEL_REGISTRY"], encoding="utf-8") as registry:
    exercises = set(json.load(registry))
assert REQUIRED <= exercises, f"the registry has no model for {sorted(REQUIRED - exercises)}"
for exercise in ["sit_to_stand", *sorted(exercises)]:
    status = analysis.settings(exercise)
    assert status["status"] == "ready", f"{exercise}: {status['error']}"
health = next(route.endpoint for route in app.routes if getattr(route, "path", None) == "/api/health")
assert health() == {"ok": True}, health()
print("smoke ok:", {exercise: analysis.settings(exercise)["model_input_version"]
                    for exercise in ["sit_to_stand", *sorted(exercises)]})
