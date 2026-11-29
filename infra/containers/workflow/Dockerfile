FROM python:3.11-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MPLCONFIGDIR=/tmp/matplotlib
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libegl1 libgles2 libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
COPY infra/containers/workflow/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd --uid 10001 --no-create-home worker
COPY data_pipeline /app/data_pipeline
COPY infra/worker /app/infra/worker
# Same file and URL as data_pipeline/youtube_pose.py MODEL_URL; the build fails if it changes.
# The folder is made first: --chmod would also apply to folders ADD creates.
RUN mkdir -p /app/data/models
ADD --chmod=644 --checksum=sha256:5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1 \
    https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task \
    /app/data/models/pose_landmarker_full.task
COPY form-analysis-model/form_analysis /app/form-analysis-model/form_analysis
COPY infra/containers/workflow/smoke.py /app/smoke.py
RUN chmod 1777 /tmp
VOLUME ["/tmp"]
USER 10001
ENTRYPOINT ["python", "-m", "infra.worker.workflow_worker"]
