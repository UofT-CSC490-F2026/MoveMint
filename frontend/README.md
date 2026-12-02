# MoveMint frontend

The patient and clinician web app. React 18 + Vite, JSX, Tailwind CSS v4. Design context lives in
`../PRODUCT.md` and `../.impeccable/` (Impeccable design skill).

## Run it

```bash
cd frontend
npm install
npm run dev          # http://localhost:5174
```

Everything runs on mock data by default, so no backend is needed.

### Exercise voice in Chrome

Speech uses Chrome's available English voices by default, without an AWS speech service. The app prefers
natural/enhanced voices and Google voices when available. Voice availability and quality depend on the device.
To choose a specific voice, add its exact name to `.env.local`, for example
`VITE_BROWSER_VOICE=Google US English`, then restart Vite. If that voice is missing, the app picks another English voice.
To see the available names in Chrome DevTools, run
`speechSynthesis.getVoices().map(voice => voice.name)`; if the list is empty, try again after a moment.

Live exercise instructions and count-in numbers finish speaking before the next timed step. Calibration starts
after its spoken instruction finishes. Routine feedback waits for the current line and keeps only the latest waiting
update per category (rep count or correction); tracking-loss and stop-hand prompts can interrupt.
Displayed coaching is logged even with sound off or repeated speech suppressed. Pause, Stop and leaving the screen clear pending speech; muting continues
the steps silently. A hard timeout recovers stuck browser speech. Camera framing, stop gestures and fall detection
remain active while the calibration instruction speaks; calibration recording waits until the instruction ends.
Server audio remains optional: set `VITE_SPEECH_PROVIDER=server` only when `/api/speech` is available.

Rejected attempts wait four seconds for a correction, then say "Let's try that one again" if none arrives.
An explicit coaching failure triggers this fallback sooner; safety prompts take priority. Corrections received
during a safety prompt are held until it clears. A correction, successful retry, Pause or leaving the session
cancels any pending fallback. The separate 45-second coaching stream timeout stays unchanged.
Tune `VITE_COACHING_RETRY_MS` in `.env.local` and restart Vite to change the four-second delay.
Development console messages labelled `[coaching] cue timing` report `waitAfterAssessmentMs` separately from
the request's total latency. Use several test sessions to choose a delay just above typical cue arrival;
for example, 6000–8000 ms if corrections usually arrive about five seconds after assessment.

A build for the deployed demo needs the real settings, or it silently falls back to mocks: put
`VITE_USE_MOCKS=false`, `VITE_COGNITO_REGION` and `VITE_COGNITO_CLIENT_ID` in git-ignored
`.env.production.local`, then `npm run build` with Node 22 (upload steps in `infra/DEPLOYMENT.md`).

Try other Today screen states by adding `?state=` to the address:
`notStarted`, `inProgress` (default), `allDone`, `restDay`, `error`.

## Run with the backend: clinicians and patients

The real backend in dev mode, with the seed's demo clinic. You sign in as one person at a time;
`scripts/dev-as.sh` switches who.

**Once, from the repo root** (first terminal: keep uvicorn running):

```bash
docker compose -f backend/docker-compose.yml up -d
set -a; source backend/.env; set +a
alembic -c backend/alembic.ini upgrade head
python -m backend.app.seed
NOTIFY_MODE=log uvicorn backend.app.main:app --reload --port 8000
```

**Each time you switch person** (second terminal, any folder in the repo):

```bash
sh frontend/scripts/dev-as.sh dev-margaret
cd frontend && npm run dev
```

Then open a **new tab** at http://localhost:5174 (a tab that was already open can keep the last person) and
press Sign in. The script says who it switched to, and each clinician's patient list is different (table
below), so you can tell at a glance who you are.

### Who's in the demo clinic, "Maple Street Physio (demo)"

| Person             | Switch with                        | Role                                          | What you should see                                                                |
| ------------------ | ---------------------------------- | --------------------------------------------- | ---------------------------------------------------------------------------------- |
| Lee                | `dev-clinician`                    | Head (also treats patients)                   | **Team** in the nav. Patients: Margaret; Walter and Ruth tagged "Not on care team" |
| Sam                | `dev-sam`                          | Clinician                                     | Patients: Walter only. No Team                                                     |
| Priya              | `dev-priya`                        | Clinician                                     | Patients: Ruth; Margaret tagged "View only". No Team                               |
| Margaret           | `dev-margaret`                     | Patient (main clinician Lee, Priya view only) | Today; Settings > "Your care team": Lee and Priya                                  |
| Walter             | `dev-walter`                       | Patient (Sam's)                               | Today                                                                              |
| Ruth               | `dev-ruth`                         | Patient (Priya's)                             | Today                                                                              |
| Jordan             | `dev-jordan jordan@clinic.example` | Invited clinician, not joined yet             | The invitation: "Lee invited you to join…"                                         |
| Anyone else        | any unlisted name, e.g. `dev-new`  | No account                                    | The patient "Enter your code" screen (try `DEMO2026`)                              |
| Someone you invite | `dev-<name> <the invited email>`   | Invited clinician or head                     | The invitation for that email                                                      |

Lee's sign-in is `dev-clinician`, not `dev-lee` (it was named before the clinic existed), so `dev-lee` is
"anyone else".

### Things to try

| To see                      | Do this                                                                                                                                                                                                                            |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A head                      | As Lee: Team page (members, roles, Jordan's open invitation). The only head can't be removed or made a clinician                                                                                                                   |
| A head not on the care team | As Lee, open Walter: read only, with **Add me to the care team**, which unlocks changes                                                                                                                                            |
| View-only access            | As Priya, open Margaret: notes work; Change plan, Acknowledge and the programme buttons are off, with a line saying why                                                                                                            |
| Not on the care team        | As Sam, Margaret isn't on the list (her page is "Patient not found")                                                                                                                                                               |
| Changing a care team        | As Lee, open a patient > Care team > **Change care team**: add someone, set access, choose the main clinician                                                                                                                      |
| Unwell alerts               | As Margaret, "I feel unwell": the uvicorn terminal logs an email to `lee@clinic.example` (her main clinician)                                                                                                                      |
| Accepting an invitation     | `dev-as.sh dev-jordan jordan@clinic.example`: accept, check your details, land on an empty patient list                                                                                                                            |
| Inviting someone            | As Lee, Team > Invite (e.g. Pat, `pat@clinic.example`), then `dev-as.sh dev-pat pat@clinic.example`                                                                                                                                |
| No invitation for an email  | `dev-as.sh dev-nobody nobody@clinic.example`: the patient code screen, not an invitation                                                                                                                                           |
| A patient's email invited   | As Lee, invite `margaret@example.com`; then `dev-as.sh dev-margaret margaret@example.com` and go to `/clinician-invite`: "Use your work email"                                                                                     |
| Removing a clinician        | As Lee, Team > Remove Sam > choose a new main clinician for Walter > Remove; then as Sam: "You're no longer part of a clinic"                                                                                                      |
| A new clinic                | `python -m backend.app.admin create-clinic --name "Birch Physio" --head-first-name Hana --head-email hana@birch.example` (repo root, after `source backend/.env`), then `dev-as.sh dev-hana hana@birch.example` and accept as head |

Some of these change the data (removing Sam, accepting invitations). `python -m backend.app.seed` adds back
what's missing but doesn't undo changes; for a clean start, drop and recreate the `movemint` database, then run
the migrations and the seed again.

### Without a backend (mock mode)

`npm run dev` with no `.env.local` (or `VITE_USE_MOCKS` unset). Data lives in the browser tab: open a new tab to
start over. Any 6 digits work as the email code.

| Person      | Sign in with                                 | Role                                            |
| ----------- | -------------------------------------------- | ----------------------------------------------- |
| Lee         | `lee@example.com`                            | Head; every mock patient's main clinician       |
| Margaret    | `margaret@example.com`                       | Patient                                         |
| Jordan      | `jordan@example.com`, at `/clinician-invite` | Invited clinician: makes an account and accepts |
| Anyone else | any other email, at `/clinician-invite`      | No invitation found                             |

Sam and Priya are in Lee's clinic (Team page, care teams), but mock mode can't sign in as them.

## Mock data vs. the real backend

Screens get all their data from `src/api/index.js`, which picks one of two sets of the same functions when the app
is built: `src/api/http.js` calls the backend under `/api`, and `src/mocks/api.js` answers in the browser from the fake
data in `src/mocks/`. `VITE_USE_MOCKS=false` picks the real one, and a production build then contains no mock code
(`npm run check:bundle` checks). `test/apiParity.test.js` keeps the two in step. The calls:

| Function                                                                                                | Backend today                                                                                                                  | Source                             |
| ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------- |
| `getToday()`                                                                                            | `GET /api/today`                                                                                                               | mock unless `VITE_USE_MOCKS=false` |
| `saveExerciseResult()`                                                                                  | `POST /api/results`                                                                                                            | mock unless `VITE_USE_MOCKS=false` |
| `reportUnwell()`                                                                                        | `POST /api/alerts/unwell` (saved; the clinician is emailed, and the emergency contact texted if the patient agreed)            | mock unless `VITE_USE_MOCKS=false` |
| `getEmergencyContact()`, `saveEmergencyContact()`, `removeEmergencyContact()`                           | `GET`/`PUT`/`DELETE /api/me/emergency-contact`                                                                                 | mock unless `VITE_USE_MOCKS=false` |
| `getProgress(days)`                                                                                     | `GET /api/me/progress`                                                                                                         | mock unless `VITE_USE_MOCKS=false` |
| `getTimeZone()`, `setTimeZone(zone)`                                                                    | from `GET /api/today`; `PUT /api/me/timezone`                                                                                  | mock unless `VITE_USE_MOCKS=false` |
| `listPatients()`, `getPatientDetail(id)`, `savePlan(id, plan)`, `acknowledgeUnwellReport(id, reportId)` | `GET /api/patients`, `GET /api/patients/{id}`, `PUT /api/patients/{id}/plan`, `POST .../unwell-reports/{reportId}/acknowledge` | mock unless `VITE_USE_MOCKS=false` |
| `previewBulkReminders(ids)`, `sendBulkReminders(ids)`                                                   | `POST /api/reminders/bulk/preview`, `POST /api/reminders/bulk` (clinicians; see Bulk reminders below)                          | mock unless `VITE_USE_MOCKS=false` |
| `addNote(patientId, body)`                                                                              | `POST /api/patients/{id}/notes` (notes and plan history also come with the patient detail)                                     | mock unless `VITE_USE_MOCKS=false` |
| `listReferralCodes()`, `createReferralCode(days)`, `expireReferralCode(code)`                           | `/api/referral-codes`                                                                                                          | mock unless `VITE_USE_MOCKS=false` |
| `createInvite({firstName, email, daysValid})`, `resendInvite(code)`                                     | `/api/invites`                                                                                                                 | mock unless `VITE_USE_MOCKS=false` |
| `lookupInvite(code)`, `redeemReferralCode({referralCode, birthYear?})`                                  | `/api/invites/lookup`, `/api/me/referral-code`                                                                                 | mock unless `VITE_USE_MOCKS=false` |
| `getExerciseTrends(id, weeks)`                                                                          | `GET /api/patients/{id}/exercise-trends?weeks=12`                                                                              | mock unless `VITE_USE_MOCKS=false` |
| `getAlertEmail()`, `setAlertEmail(email)`                                                               | `GET`/`PUT /api/me/alert-email` (clinicians; 422 `invalid_email` for a bad address)                                            | mock unless `VITE_USE_MOCKS=false` |
| `getMe()`                                                                                               | `GET /api/me`                                                                                                                  | mock unless `VITE_USE_MOCKS=false` |
| `signUpPatient()`                                                                                       | `POST /api/patients`                                                                                                           | mock unless `VITE_USE_MOCKS=false` |
| `uploadSession(payload)`                                                                                | `POST /api/sessions` (`backend/`)                                                                                              | mock unless `VITE_USE_MOCKS=false` |

To use the real backend, copy `.env.example` to `.env.local`, set `VITE_USE_MOCKS=false`, and start
the API from the repo root with `uvicorn backend.app.main:app --reload --port 8000` (see
`../backend/README.md`). Vite proxies `/api` to it; set `API_PROXY_TARGET` to point somewhere else.
Uploads need a signed-in patient: see Sign-in below.

## How it behaves

Each part of the app, in detail, in [docs/frontend/](../docs/frontend/):

- [Sign-in](../docs/frontend/sign-in.md): email codes, joining with a care team's code, invites
- [Camera exercise and the possible fall check-in](../docs/frontend/camera-exercise.md)
- [Live form feedback](../docs/frontend/live-feedback.md)
- [Prescriptions](../docs/frontend/prescriptions.md): sets, side, position, load, rest, days
- ["I feel unwell" alerts](../docs/frontend/unwell-alerts.md)
- [Settings, text size and accessibility](../docs/frontend/settings-and-accessibility.md)
- [Privacy and programme screens](../docs/frontend/privacy-and-programme.md)
- [Clinician screens](../docs/frontend/clinician-screens.md), including bulk reminders

## Tests

```bash
npm install          # once, after pulling (adds Vitest and Testing Library)
npm test             # all tests, once
npm run test:watch   # re-run on save
```

The same checks CI runs (`.github/workflows/tests.yml`), and the release check:

```bash
npm run lint             # ESLint, including the React hooks rules
npm run typecheck        # files marked // @ts-check (lib/, auth/, hooks/, config.js...)
npm run test:coverage    # the tests, plus a coverage floor on fall detection, the contact channel and the counters
npm run format           # Prettier
npm run build && npm run check:bundle   # a production build: no mock or dev code, no dev token, entry under 400 kB
npm run analyze          # dist/stats.html: what's in each chunk
```

The tests in `test/` render the whole app in jsdom and click through it the way a person would
(by visible labels and roles), in mock mode. Tests of the real API stub `fetch` and check what is
sent. They also check accessibility basics: focus moves to the new heading, errors are tied to their
field, nothing relies on colour alone.

| File                                                                                                  | Covers                                                                                                       |
| ----------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| `auth.test.jsx`                                                                                       | sign in with an email code, joining with a code, idle timeout, expired sign-in, the Cognito calls            |
| `framing.test.jsx`                                                                                    | where to stand, laptop angle, the outline, the raised hand                                                   |
| `exercises.test.jsx`                                                                                  | the exercise registry and camera counters                                                                    |
| `session.test.jsx`                                                                                    | an exercise session saving to `/api/results`, "I feel unwell"                                                |
| `screens.test.jsx`                                                                                    | Help and the emergency contact, time zone, Progress                                                          |
| `settings.test.jsx`                                                                                   | Settings: nav, sections (no password or sign-in app), alert email; the `/api` calls                          |
| `clinician.test.jsx`                                                                                  | patient list, patient detail, plan editor, referral codes                                                    |
| `profile.test.jsx`                                                                                    | Settings: name, email (mock and Cognito), clinician time zone                                                |
| `prescription.test.jsx`                                                                               | prescriptions in words, Today, set-by-set sessions and rest, the plan editor's new fields                    |
| `trends.test.jsx`                                                                                     | each exercise over time: charts, words, table, gaps, axe, the real call                                      |
| `sessionFlow.test.js`                                                                                 | an exercise session's steps (the reducer in `lib/session/sessionFlow.js`), without rendering                 |
| `joinFlow.test.js`                                                                                    | joining's rules: which step shows, each step's checks, where errors go                                       |
| `liveSessionScreen.test.jsx`, `liveSessionEngine.test.jsx`                                            | the camera exercise screen; the session engine it runs on, frame by frame                                    |
| `safetyCopy.test.jsx`                                                                                 | the exact 911 and safety wording (`src/copy/safety.js`), on screen and spoken                                |
| `uploadContract.test.js`                                                                              | the session upload the pipeline receives (checked again by `backend/tests/test_frontend_upload_contract.py`) |
| `apiParity.test.js`                                                                                   | the real and mock APIs offer the same calls                                                                  |
| `routes.test.jsx`                                                                                     | who may see each screen, and each screen's title                                                             |
| `hooks.test.jsx`, `dialog.test.jsx`, `storage.test.js`, `cn.test.js`                                  | `useLoad`, `useAction`, `<Dialog>`, what's kept on the device, class merging                                 |
| `accessHistory`, `reminders`, `patientTrend`, `programme`, `yourInformation`, `displayFollowsAccount` | one feature each (`.test.jsx`)                                                                               |
| `prescription-camera.test.jsx`                                                                        | camera sets uploaded with set_index, the plan editor's load and side                                         |

### End-to-end tests

`e2e/` runs every user flow in Chromium against the real backend (CI: the `e2e` job, on every PR):

```bash
docker compose -f backend/docker-compose.yml up -d   # from the repo root; Postgres
pip install -r backend/requirements-dev.txt         # the backend, in the repo's .venv
npx playwright install chromium                     # once
npm run e2e                                         # starts both servers, then the tests
```

- **Backend:** `e2e/server.py` empties and migrates its own database, `movemint_e2e` (never `movemint`), seeds
  it, and starts uvicorn on port 8010 with `AUTH_MODE=cognito` and `NOTIFY_MODE=log`. If your Postgres role
  can't create databases, create it once as a superuser (`CREATE DATABASE movemint_e2e OWNER movemint`), or point
  `E2E_DATABASE_URL` elsewhere. `E2E_PYTHON` picks the Python (default: the repo's `.venv`).
- **Sign-in:** `e2e/fake-cognito.js` answers the app's Cognito calls in the browser (`page.route`): email codes,
  sign-up, email changes, `DeleteUser`. Codes land in a mailbox the tests read; tokens are signed with
  `e2e/.keys/`, whose public key the backend trusts (`COGNITO_JWKS_FILE`). Nothing reaches AWS.
- **Data:** each test makes its own clinic (`e2e/db_helper.py world`: head Hana, clinicians Cole and Vi,
  patients Pat and Quinn), so tests run in parallel. The helper also reads the alert outbox and invite codes.
- **Not covered:** counting reps with the camera. Chromium's fake webcam shows a test pattern, so MediaPipe finds
  nobody; the tests check the camera starts, and count by tapping.

| Spec                | Covers                                                                                                                      |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| `auth.spec.js`      | email codes (wrong, expired, stopped), unknown email, sign out, idle timeout, who sees which screen                         |
| `join.spec.js`      | care team code, bad year of birth, expired and used codes and invites, joining a care team, free account                    |
| `patient.spec.js`   | tap-to-count saved (Today, Progress, clinician), "I feel unwell" alerts, the fake webcam                                    |
| `settings.spec.js`  | name, year of birth, time zone, text size, email change, emergency contact, access history, add a clinician, delete account |
| `clinician.spec.js` | unwell report and notes, plan change, locked exercise, referral codes, email invite, bulk reminder, alert email             |
| `head.spec.js`      | inviting and removing clinicians, care teams, view-only and head access, another clinic                                     |
| `a11y.spec.js`      | an axe scan (WCAG 2.1 AA) of each main screen                                                                               |

## Supported browsers

Chrome or Edge 111, Firefox 114 and Safari 16.4 or newer: what Tailwind CSS v4 needs, set as `build.target` in
`vite.config.js`. On iPads that means iPadOS 16.4 or later (iPad 5th generation, Air 3, mini 5 and newer). The
camera exercise also needs WebAssembly and WebGL; on a device without them it offers tap-to-count instead.

## Structure

```
src/
  config.js          build settings (VITE_*), read in one place
  api/               the only place screens get data from: index.js picks http.js (real) or the mock
  mocks/             mock mode: api.js (the same calls as api/http.js) and its fictional demo data
  auth/              who is signed in (AuthContext), sign-in providers, tokens, idle timeout
  data/              reads the exercise registry (../exercises/*.json); screens get exercises from here
  hooks/             useLoad, useAction, useCamera
  lib/               logic with no React: format, storage (everything kept on the device), invite, ...
    pose/            MediaPipe capture (pose.js, the payload_version "1" contract), framing, calibration,
                     fall detection, and counters/ (one per exercise the camera counts)
    session/         the live session engine, coaching, uploads
    speech/          spoken coaching, spoken lines, voice answers
  components/
    ui/              building blocks: Button, TextField, Heading, Icons, Logo, Pictogram, RouteLine
    layout/          AppShell (header + nav), StepLayout, ErrorBoundary
    settings/        the sections of Settings
    session/         the exercise session's screens
    clinician/       clinician sections; patient-detail/ holds PatientDetail's
  pages/             routes only: Today, Session, Welcome / SignIn / Join, Progress, Help, Settings, ...
    clinician/       PatientList, PatientDetail, PlanEditor, ReferralCodes, RecordBaseline, Team
  ../public/         the font (Atkinson Hyperlegible Next, OFL), home-screen icons and manifest; mediapipe/ is copied in
```

## Adding an exercise

See `../exercises/README.md`. In short: a JSON file in `exercises/` (shared with the backend), a
pictogram in `src/components/ui/Pictogram.jsx` (a plain figure until then) and, if the camera counts it,
a counter in `src/lib/pose/counters/` plus the pipeline's side. Plans, Today and tap-to-count pick it up.

## Design rules (short version)

- Tokens are in `src/index.css` (`@theme`). Use them, not raw colours.
- Patient text is never below 20px (`text-body`); controls are at least 64px tall.
- One primary (mint) button per screen. Vermilion only for Stop / I feel unwell.
- Status is always written in words as well as shown by colour or shape.
