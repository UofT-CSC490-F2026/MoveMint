FROM python:3.11-slim-bookworm@sha256:f06d01d4ba3f8ad5af45a3ec87df19c1d317d8e8961edc0fabda61811af6f7cf

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY a2/infra/containers/clinical/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd --uid 10001 --no-create-home worker
COPY a2/pipelines /app/a2/pipelines
USER 10001
ENTRYPOINT ["python", "-m", "a2.pipelines.clinical"]
