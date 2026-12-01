#!/bin/bash
# (Re)start the MoveMint API container on the demo host. Run by movemint-api.service at boot and by
# infra/scripts/deploy_api.py through SSM Run Command. Settings come from SSM parameters under
# $PARAM_PREFIX and the database password from RDS's Secrets Manager secret; they are written to a
# root-only env file on tmpfs, never to the disk or the command line.
set -euo pipefail

source /etc/movemint/host.env   # AWS_REGION, PARAM_PREFIX, LOG_GROUP (written by user data)
RUN_DIR=/run/movemint
ENV_FILE=$RUN_DIR/api.env
install -d -m 700 "$RUN_DIR"
umask 077

params=$(aws ssm get-parameters-by-path --region "$AWS_REGION" --path "$PARAM_PREFIX" --with-decryption \
  --query 'Parameters[].{n:Name,v:Value}' --output json)
value() { jq -r --arg n "$PARAM_PREFIX/$1" '.[] | select(.n == $n) | .v' <<<"$params"; }

IMAGE=$(value IMAGE)
SECRET_ARN=$(value DB_SECRET_ARN)
DB_HOST=$(value DB_HOST)
DB_NAME=$(value DB_NAME)
secret=$(aws secretsmanager get-secret-value --region "$AWS_REGION" --secret-id "$SECRET_ARN" \
  --query SecretString --output text)
database_url=$(jq -r --arg host "$DB_HOST" --arg db "$DB_NAME" \
  '"postgresql+psycopg://\(.username | @uri):\(.password | @uri)@\($host):5432/\($db)?sslmode=require"' <<<"$secret")

{
  # Every parameter except the host's own keys becomes an app setting.
  jq -r --arg p "$PARAM_PREFIX/" '.[] | select((.n | ltrimstr($p)) as $k
      | ["IMAGE", "DB_SECRET_ARN", "DB_HOST", "DB_NAME"] | index($k) | not)
    | "\(.n | ltrimstr($p))=\(.v)"' <<<"$params"
  echo "DATABASE_URL=$database_url"
  echo "AWS_REGION=$AWS_REGION"
  echo "AWS_DEFAULT_REGION=$AWS_REGION"
} >"$ENV_FILE"

registry=${IMAGE%%/*}
aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$registry" >/dev/null
docker pull --quiet "$IMAGE" >/dev/null

# Sessions and coaching-voice clips live on the /data volume; the container runs as uid 10001.
install -d -o 10001 -g 10001 /data/frontend /data/frontend/landing /data/frontend/silver /data/frontend/gold \
  /data/speech

# Migrations first, with the new image: a failed upgrade leaves the running container alone.
docker run --rm --env-file "$ENV_FILE" --read-only --tmpfs /tmp "$IMAGE" python -m backend.app.migrate upgrade

docker rm -f movemint-api >/dev/null 2>&1 || true
docker run -d --name movemint-api --restart unless-stopped --env-file "$ENV_FILE" \
  --read-only --tmpfs /tmp -p 8000:8000 -v /data:/data \
  --log-driver awslogs --log-opt awslogs-region="$AWS_REGION" --log-opt awslogs-group="$LOG_GROUP" \
  --log-opt awslogs-stream=api "$IMAGE" >/dev/null

for _ in $(seq 1 30); do
  # The app refuses requests without CloudFront's secret header; read from a pipe so it stays out of `ps`.
  if printf 'X-Origin-Secret: %s\n' "$(value ORIGIN_SECRET)" \
      | curl -fsS -H @- http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    echo "movemint-api running $IMAGE"
    exit 0
  fi
  sleep 2
done
echo "movemint-api did not become healthy" >&2
docker logs --tail 50 movemint-api >&2 || true
exit 1
