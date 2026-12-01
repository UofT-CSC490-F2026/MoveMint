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

# The real API, not the mocks (index.html records the flag the build was made with).
grep -q '<meta name="movemint-use-mocks" content="false"' dist/index.html || fail "built without VITE_USE_MOCKS=false"

# No developer sign-in token. config.js leaves them out of production builds; this checks it stayed so,
# and that nothing copies the whole import.meta.env object (with every VITE_* value) into the bundle.
grep -Eq 'VITE_DEV_(ID_)?TOKEN:`[^`]' "${chunks[@]}" && fail "contains a VITE_DEV_TOKEN or VITE_DEV_ID_TOKEN value (check frontend/.env.local)"
grep -q 'VITE_USE_MOCKS:`' "${chunks[@]}" && fail "contains the whole import.meta.env object; read settings through src/config.js"
if [ -f .env.local ]; then
  token=$(sed -n 's/^VITE_DEV_TOKEN=//p' .env.local | head -n 1)
  [ -n "$token" ] && grep -qF -- "$token" "${chunks[@]}" && fail "contains the VITE_DEV_TOKEN from frontend/.env.local"
fi

# No mock mode: api/index.js and vite.config.js leave src/mocks/ out of a real-API build. DEMO2026 is the
# demo referral code, the clinic name is in the fake data, the sentence is the mock API's, and the hint is Welcome's.
for marker in DEMO2026 "Maple Street Physio" "No coaching voice in mock mode" "Developer mode"; do
  grep -qF -- "$marker" "${chunks[@]}" && fail "contains mock or developer code (\"$marker\"): see src/api/index.js"
done

[ "$failed" -eq 0 ] && echo "check-bundle: ok (${#chunks[@]} chunk(s))"
exit "$failed"
