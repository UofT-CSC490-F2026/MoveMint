# The MoveMint API for the demo host: one uvicorn worker (live coaching keeps its context in memory).
# Built from the repository root by infra/scripts/publish_api_image.py, which passes the model to ship.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    FRONTEND_CONFIG=none FORM_MODEL_PATH=/app/model/model.joblib \
    FORM_EXERCISE_MODEL_REGISTRY=/app/model/exercise_models.json \
    FORM_FEEDBACK_MODE=heuristic FORM_FAST_LIVE_ENABLED=true
WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
COPY form-analysis-model/requirements-llm.txt /app/form-analysis-model/requirements-llm.txt
# boto3 sends email (SES) and texts (SNS); Lambda had it built in, this image doesn't.
RUN pip install --no-cache-dir -r /app/backend/requirements.txt boto3==1.43.118 && useradd --uid 10001 --no-create-home api
COPY backend/__init__.py backend/alembic.ini /app/backend/
COPY backend/app /app/backend/app
COPY backend/migrations /app/backend/migrations
COPY data_pipeline /app/data_pipeline
COPY exercises /app/exercises
COPY form-analysis-model/form_analysis /app/form-analysis-model/form_analysis
COPY form-analysis-heuristic/form_heuristics /app/form-analysis-heuristic/form_heuristics
# The evaluated models to serve: sit-to-stand (model.joblib), the other exercises and their registry
# (exercise_models.json). publish_api_image.py copies them here before the build.
COPY infra/containers/api/build /app/model
COPY infra/containers/api/smoke.py /app/smoke.py
USER 10001
EXPOSE 8000
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
