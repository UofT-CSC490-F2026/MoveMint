FROM python:3.11-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    FRONTEND_CONFIG=none FRONTEND_LANDING_URI=/data/frontend/landing \
    FRONTEND_SILVER_URI=/data/frontend/silver FRONTEND_GOLD_URI=/data/frontend/gold \
    DEV_KEYS_DIR=/data/dev-keys AUTH_MODE=cognito \
    FORM_FEEDBACK_MODE=heuristic FORM_FAST_LIVE_ENABLED=true
WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
COPY form-analysis-model/requirements-llm.txt /app/form-analysis-model/requirements-llm.txt
RUN pip install --no-cache-dir -r backend/requirements.txt && useradd --uid 10001 --no-create-home worker
COPY backend /app/backend
COPY exercises /app/exercises
COPY data_pipeline /app/data_pipeline
COPY form-analysis-heuristic/form_heuristics /app/form-analysis-heuristic/form_heuristics
COPY form-analysis-model/form_analysis /app/form-analysis-model/form_analysis
COPY form-analysis-model/exercise_models.json /app/form-analysis-model/exercise_models.json
COPY form-analysis-model/artifacts /app/form-analysis-model/artifacts
RUN mkdir -p /data/frontend/landing /data/frontend/silver /data/frontend/gold /data/dev-keys && chown -R 10001:10001 /data
USER 10001
EXPOSE 8000
VOLUME ["/data"]
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
