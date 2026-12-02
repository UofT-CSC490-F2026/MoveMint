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
# config.js reads each setting by name, so the bundle would hold a token's value with no label beside it:
# look for the values themselves, from the environment and from every .env file a production build reads.
grep -q 'VITE_USE_MOCKS:`' "${chunks[@]}" && fail "contains the whole import.meta.env object; read settings through src/config.js"
for name in VITE_DEV_TOKEN VITE_DEV_ID_TOKEN; do
  values=("${!name:-}")
  for file in .env .env.local .env.production .env.production.local; do
    [ -f "$file" ] && values+=("$(sed -n "s/^${name}=//p" "$file" | tail -n 1 | sed -e 's/^["'\'']//' -e 's/["'\'']$//')")
  done
  for value in "${values[@]}"; do
    [ -n "$value" ] && grep -qF -- "$value" "${chunks[@]}" && fail "contains the $name value (from the environment or a frontend/.env file)"
  done
done

# No mock mode: api/index.js and vite.config.js leave src/mocks/ out of a real-API build. DEMO2026 is the
# demo referral code, the clinic name is in the fake data, the sentence is the mock API's, and the hint is Welcome's.
for marker in DEMO2026 "Maple Street Physio" "No coaching voice in mock mode" "Developer mode"; do
  grep -qF -- "$marker" "${chunks[@]}" && fail "contains mock or developer code (\"$marker\"): see src/api/index.js"
done

# What every visitor downloads first (the script index.html loads) stays small: clinician screens and the
# camera session are loaded only when opened (routes.jsx). 336 kB at 2026-11-30; this leaves room to grow.
ENTRY_BUDGET_KB=400
entry=$(sed -n 's|.*<script type="module" crossorigin src="/\(assets/[^"]*\.js\)".*|\1|p' dist/index.html | head -n 1)
if [ -z "$entry" ]; then
  fail "can't find the entry script in dist/index.html"
else
  entry_kb=$(( $(wc -c < "dist/$entry") / 1000 ))
  [ "$entry_kb" -gt "$ENTRY_BUDGET_KB" ] && fail "the entry bundle is ${entry_kb} kB, over ${ENTRY_BUDGET_KB} kB: load the new code with React.lazy, or raise the budget on purpose"
fi

[ "$failed" -eq 0 ] && echo "check-bundle: ok (${#chunks[@]} chunk(s), entry ${entry_kb:-?} kB)"
exit "$failed"
