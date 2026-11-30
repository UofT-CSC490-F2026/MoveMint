#!/usr/bin/env bash
# Checks a production build before it ships: npm run build && npm run check:bundle.
# Run by release-check.yml and by release step B in infra/DEPLOYMENT.md (a build on a laptop also reads
# frontend/.env.local, so a developer's VITE_DEV_TOKEN would otherwise go out in the bundle).
# Searches every chunk, not only index-*.js, so it keeps working after code splitting (4.1).
set -euo pipefail
cd "$(dirname "$0")/.."

shopt -s nullglob
chunks=(dist/assets/*.js)
if [ ${#chunks[@]} -eq 0 ]; then
  echo "check-bundle: no dist/assets/*.js; run npm run build first" >&2
  exit 1
fi

failed=0
fail() {
  echo "check-bundle: $1" >&2
  failed=1
}

# The real API, not the mocks. (When config.js (3.9) reads the flag once, this text may change; update
# the check with it.)
grep -q 'VITE_USE_MOCKS:`false`' "${chunks[@]}" || fail "built without VITE_USE_MOCKS=false"

# No developer sign-in token (an empty value is fine).
grep -Eq 'VITE_DEV_(ID_)?TOKEN:`[^`]' "${chunks[@]}" && fail "contains a VITE_DEV_TOKEN or VITE_DEV_ID_TOKEN value (check frontend/.env.local)"

# Add as they land: DEMO2026 and movemint.mock. (3.1), debugFall (9.9), devProvider (9.2).

[ "$failed" -eq 0 ] && echo "check-bundle: ok (${#chunks[@]} chunk(s))"
exit "$failed"
