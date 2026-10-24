FROM python:3.11-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MPLCONFIGDIR=/tmp/matplotlib
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libegl1 libgles2 libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
COPY a2/infra/containers/workflow/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd --uid 10001 --no-create-home worker
COPY a2/pipelines /app/a2/pipelines
COPY a2/infra/worker /app/a2/infra/worker
COPY a2/models/pose_landmarker_full.task /app/a2/models/pose_landmarker_full.task
# Training code only; configs, reports and the git registry arrive as pinned run inputs or stay in git.
COPY a2/models/*.py /app/a2/models/
COPY a2/infra/containers/workflow/smoke.py /app/smoke.py
RUN chmod 1777 /tmp
VOLUME ["/tmp"]
USER 10001
ENTRYPOINT ["python", "-m", "a2.infra.worker.workflow_worker"]
