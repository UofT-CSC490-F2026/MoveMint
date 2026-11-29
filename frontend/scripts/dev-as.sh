#!/bin/sh
# Sign the frontend in as one person from the backend's dev data (AUTH_MODE=dev), by writing
# frontend/.env.local. Works from any folder in the repo. Then restart `npm run dev` and open a new tab.
#
#   sh frontend/scripts/dev-as.sh dev-sam                              # Sam, a clinician
#   sh frontend/scripts/dev-as.sh dev-jordan jordan@clinic.example     # with a verified email: accepting an invitation
#
# The people are listed in frontend/README.md, "Run with the backend: clinicians and patients".
set -e

if [ -z "$1" ]; then
  echo "Usage: sh frontend/scripts/dev-as.sh <sub> [email]   e.g. dev-clinician (Lee), dev-sam, dev-margaret" >&2
  exit 1
fi

root=$(git rev-parse --show-toplevel)
cd "$root"
token=$(python -m backend.app.dev_auth token "$1")
id_token=""
if [ -n "$2" ]; then
  id_token=$(python -m backend.app.dev_auth token "$1" --id-email "$2")
fi
printf "VITE_USE_MOCKS=false\nVITE_DEV_TOKEN=%s\nVITE_DEV_ID_TOKEN=%s\n" "$token" "$id_token" > frontend/.env.local
echo "frontend/.env.local now signs in as $1${2:+ ($2)}. Restart npm run dev, then open a new tab."
