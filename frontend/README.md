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

Try other Today screen states by adding `?state=` to the address:
`notStarted`, `inProgress` (default), `allDone`, `restDay`, `error`.

## Mock data vs. the real backend

All data goes through `src/api/index.js`. Each function is either mocked or calls `/api`:

| Function | Backend today | Source |
|---|---|---|
| `getToday()` | `GET /api/today` | mock unless `VITE_USE_MOCKS=false` |
| `saveExerciseResult()` | `POST /api/results` | mock unless `VITE_USE_MOCKS=false` |
| `reportUnwell()` | `POST /api/alerts/unwell` (saved; the clinician is emailed, and the emergency contact texted if the patient agreed) | mock unless `VITE_USE_MOCKS=false` |
| `getEmergencyContact()`, `saveEmergencyContact()`, `removeEmergencyContact()` | `GET`/`PUT`/`DELETE /api/me/emergency-contact` | mock unless `VITE_USE_MOCKS=false` |
| `getProgress(days)` | `GET /api/me/progress` | mock unless `VITE_USE_MOCKS=false` |
| `getTimeZone()`, `setTimeZone(zone)` | from `GET /api/today`; `PUT /api/me/timezone` | mock unless `VITE_USE_MOCKS=false` |
| `listPatients()`, `getPatientDetail(id)`, `savePlan(id, plan)`, `acknowledgeUnwellReport(id, reportId)` | `GET /api/patients`, `GET /api/patients/{id}`, `PUT /api/patients/{id}/plan`, `POST .../unwell-reports/{reportId}/acknowledge` | mock unless `VITE_USE_MOCKS=false` |
| `addNote(patientId, body)` | `POST /api/patients/{id}/notes` (notes and plan history also come with the patient detail) | mock unless `VITE_USE_MOCKS=false` |
| `listReferralCodes()`, `createReferralCode(days)`, `expireReferralCode(code)` | `/api/referral-codes` | mock unless `VITE_USE_MOCKS=false` |
| `getMe()` | `GET /api/me` | mock unless `VITE_USE_MOCKS=false` |
| `signUpPatient()` | `POST /api/patients` | mock unless `VITE_USE_MOCKS=false` |
| `uploadSession(payload)` | `POST /api/sessions` (`backend/`) | mock unless `VITE_USE_MOCKS=false` |

To use the real backend, copy `.env.example` to `.env.local`, set `VITE_USE_MOCKS=false`, and start
the API from the repo root with `uvicorn backend.app.main:app --reload --port 8000` (see
`../backend/README.md`). Vite proxies `/api` to it; set `API_PROXY_TARGET` to point somewhere else.
Uploads need a signed-in patient: see Sign-in below.

## Sign-in

Sign-up sends the browser's time zone, so "today" is the patient's own day (if the server doesn't know
that zone, sign-up goes ahead with Toronto). Help shows the zone in plain words ("Eastern time
(Toronto, Ottawa)"), offers this computer's zone when it differs, and lets people pick a Canadian zone.

Signed out, people see Welcome → Sign in, or "I have a code" → one question per screen: code, first
name, email, password, the 6-digit code from the email. Then the referral code is redeemed
(`POST /api/patients`) and they land on Today. Someone with an account but no code yet (backend
`not_registered`) only gets the code and name steps. Help is open to everyone; signing out is on Help.

After 15 minutes without use (`VITE_IDLE_MINUTES`) an "Are you still there?" dialog counts down 2 minutes,
then signs out. It never runs on `/session/...`, because people exercise away from the keyboard.

How sign-in works depends on the mode (`src/auth/providers.js`):

| Mode | When | Sign-in |
|---|---|---|
| mock | `VITE_USE_MOCKS` unset/true | Demo accounts: margaret@example.com (any password), lee@example.com (clinician); code `DEMO2026`; `USED2026` and `OLD20260` show the errors; any 6 digits for the email code |
| dev | `VITE_USE_MOCKS=false` + `VITE_DEV_TOKEN` | One token from `python -m backend.app.dev_auth token <sub>` (backend `AUTH_MODE=dev`) |
| cognito | `VITE_USE_MOCKS=false` + `VITE_COGNITO_REGION` + `VITE_COGNITO_CLIENT_ID` | The real user pool (not yet tried: the pool doesn't exist yet) |

Tokens are kept in sessionStorage (gone when the browser closes, never in the URL). Who the person is
always comes from `GET /api/me`; a clinician account sees a "dashboard not ready" page for now.

"Forgot your password?" on Sign in emails a code and sets a new password (Cognito `ForgotPassword`;
in mock mode any 6 digits work). Not built yet: the clinician MFA step.

## Camera exercise

Sit to stand can be done with the camera (the other exercises are counted by tapping until they
have a live counter). After the safety check and camera setup, `components/session/LiveSession.jsx`
runs the exercise; the logic is in `lib/liveSession.js` (no React, tested frame by frame).

- **Finding the spot:** a body outline follows the person left and right, dashed until they are in
  place, then solid. Anywhere across the picture is fine while the whole body is in view. One
  instruction at a time (`lib/framing.js`): step back, come closer, step left/right, or change the
  laptop angle (screen forward/back when the body would fit but is cut off, or when the camera looks
  more than 20° up or down; a level table when it leans sideways).
- **Count-in:** 5 to 1, shown large and spoken. Pause holds it; Carry on starts again from 5.
- **Calibration:** 3 s standing tall and still (one person, whole body in frame, knees straight,
  hips not drifting, not getting bigger or smaller in the picture). If they move, sit or step out, it says why and starts again. These 3 s are
  the start of the recording, as the pipeline expects (`calibration: {start_ms: 0, end_ms: 3000}`).
- **Live view:** the count in 96px "X of N" with a pulse and the number spoken; one message at a
  time with a Good/Adjust word and icon; "Camera on" always shown; Pause, Stop (asks first),
  "I feel unwell", sound on/off and "Turn camera off" (switches to tapping) always there. If no one
  is seen for 1.5 s it stops counting and says so; a camera failure offers tapping instead.
- **Walking doesn't count:** a stand-up is counted only if it ends where it began (same size and place
  in the picture) and not right up at the laptop; otherwise "Go back to your spot, so I can count". The
  pipeline checks each rep the same way (`a2/pipelines/shared/rep_screen.py`): walking is kept but
  marked `moved_from_spot` and not usable. Neither tells a squat from a sit-to-stand.
- **Raised hand:** one hand held above the head for 1.5 s stops the session, as well as the Stop button
  (never instead of it). Lowering it carries on. The raised hand is left out of the recording.
- The outline, angle, walking and hand limits are prototype values, not yet tried with different
  people, rooms or laptops.
- **Finishing:** 4 s after the target it ends by itself. The camera turns off.
- **What's sent:** never video. The joint positions (`payload_version` 1, about 5 MB a minute as
  JSON, gzipped by the browser to stay under Lambda's 6 MB request limit) upload to
  `POST /api/sessions` in the background while the patient answers "How did that feel?".
  The result (`POST /api/results`) then carries:
  - `liveSummary`: each rep (`rep`, `atMs`, `durationMs`) and each message shown (`atMs`, `text`,
    `tone`), on the recording's clock
  - `recordingId`: the recording's `session_id`
  - `sessionId`: once the upload has gone through

  Save waits up to 15 s for the upload. If it fails or is slow, the result is saved anyway and the
  upload is tried again when Today opens (`lib/pendingUploads.js`). That's in memory only, so a
  recording still waiting when the tab closes is lost; the count and summary never are. The patient
  sees their live count, not the server's measures: those are for the care team.

Exercises not introduced in clinic yet (`status: "locked"` from `/api/today`) show on Today as
dashed stops with a lock and "In clinic first". They aren't counted in "X of N done" and are never
the next one to start. If nothing is ready, Today says the care team will show them first. Opening
one directly, or the server refusing its result (`needs_baseline`), shows "Your care team will show
you this one first". Preview in mock mode with `?state=someLocked` or `?state=newPatient`.

Not built yet: form feedback (step 7).

## "I feel unwell" alerts

- **The emergency contact page** has a switch: "Yes, text Daniel when I press 'I feel unwell'". It's
  off until the patient chooses it. The page shows the exact text that would be sent, and says nothing
  else about their health is sent. Help says whether the contact will be texted.
- **The "Stop and sit down" screen** says exactly who was told, from each alert's status. For example:
  - "We emailed Lee, your clinician, ..."
  - "We sent Daniel a text ..."
  - "We are still trying to tell Lee" when the email failed
  - "will see it, but they are not told right away" when nothing was sent

  It never claims someone was told when they weren't.
- **Mock mode** behaves as if sending is on.

## Clinician screens

Clinician accounts land on `/clinician/patients` (mock: lee@example.com, any password), with their
own nav: Patients, Referral codes, Help. Denser than the patient app (16px body, WCAG AA; see the
`clinician-dashboard-ux` skill).

- **Patients:** the list sorted by who needs attention, with the reason in words (felt unwell, no
  activity, low adherence, no plan); search by name and sort by column.
- **Patient detail:** unwell reports, each saying what was sent: the email to the clinician and the
  text to the emergency contact, each sent, or not sent and why. Each has an Acknowledge button (the "Felt unwell" flag stays
  until every report is acknowledged, and shows how many are left), today's and upcoming plan with
  its history (who changed it, when, to what), notes (add-only, with author and time), a 28-day planned-vs-done chart with
  "Show as table", recent exercises, emergency contact.
- **First session in clinic** (on the patient's page): each exercise in the plan, introduced or
  locked at home. Camera exercises get **Record baseline**
  (`/clinician/patients/:id/baseline/:exerciseId`). The patient does the exercise on the clinician's
  computer with the same camera screens as at home, aiming for 3 good reps. The clinician then sees
  each rep as measured and chooses **Use as baseline** (needs 3 usable reps) or **Record again**.
  Other exercises get **Mark as done together**, with an optional note. Mock patient Ruth has
  nothing introduced yet.
- **Recent exercises:** a camera result has **Show session**. It lists each rep as counted live
  (when, how long it took, the average and range), every message the patient was told (with
  Good/Adjust), how often tracking was lost, and whether the joint positions have arrived yet.
- **Change plan:** exercises in order (move up/down, remove, add), targets, minutes, a start date
  (today or later), and a preview of what the patient will see.
- **Referral codes:** create (7–90 days), a large-print handout to copy or print, expire with a
  confirmation. Printing shows only the handout.

Not built (no backend for them yet): patient age, sets/sides/assistance level, week-over-week trend
arrows.

## Text size, colours and accessibility

**Help > Text size and colours** (everyone, signed in or not):
- **Text size:** Standard, Large (112.5%) or Largest (125%). Every size is in `rem`, so the whole
  layout scales evenly, on top of the browser's own text size.
- **Colours:** Standard, or **High contrast**: brighter background, near-black ink, solid lines, never
  pure black on pure white. Until the person chooses, colours follow the computer's "increase
  contrast" setting (`prefers-contrast: more`).
- Choices apply at once, are kept on this device (`localStorage`, `lib/display.js`), and are applied
  before the first paint.

**Checked by `test/a11y.test.jsx`** (`npm test`):
- Every text and background colour pair the screens use is at least 7:1 (WCAG AAA) in both themes.
  Mint and vermilion were darkened slightly to get there: mint `#055443`, vermilion `#942c0e`.
- axe-core finds no problems on every patient and clinician screen, including a whole session and the
  unwell screen. Colour contrast is left to the check above, because jsdom can't render.
- The settings apply, are saved, and follow the computer's setting.

**Still to check by hand** before a demo or release:
1. **200% zoom** (Ctrl/Cmd +) and **Largest** text on every patient screen: nothing cut off, no
   sideways scrolling.
2. **Keyboard only:** Tab through Today, a tap-to-count session and the unwell screen. Focus is always
   visible, and everything can be reached and used.
3. **A real screen reader** (VoiceOver: Cmd+F5): headings make sense, counts and messages are announced.
4. **On a tablet or phone:** every button is easy to hit, at least 48 px.
5. **Reduce motion** turned on in the OS: no animations; the route line and count pulse are still.

## Tests

```bash
npm install          # once, after pulling (adds Vitest and Testing Library)
npm test             # all tests, once
npm run test:watch   # re-run on save
```

The tests in `test/` render the whole app in jsdom and click through it the way a person would
(by visible labels and roles), in mock mode. Tests of the real API stub `fetch` and check what is
sent. They also check accessibility basics: focus moves to the new heading, errors are tied to their
field, nothing relies on colour alone.

| File | Covers |
|---|---|
| `auth.test.jsx` | sign in, joining with a code, idle timeout, expired sign-in |
| `framing.test.jsx` | where to stand, laptop angle, the outline, the raised hand |
| `session.test.jsx` | an exercise session saving to `/api/results`, "I feel unwell" |
| `screens.test.jsx` | Help and the emergency contact, Progress, forgot password |
| `clinician.test.jsx` | patient list, patient detail, plan editor, referral codes |

## Structure

```
src/
  api/          the only place screens get data from (mock or real)
  auth/         who is signed in (AuthContext), sign-in providers, tokens, idle timeout
  mocks/        fictional demo data
  data/         exercise registry: add an exercise here, not in screens
  lib/pose.js   MediaPipe capture + payload_version "1" contract, copied from a2/demo/frontend
  components/   AppShell (header + nav), RouteLine, Pictogram, Icons, Button
  pages/        Today, Session, Welcome / SignIn / Join / ForgotPassword, Progress, Help, EmergencyContact
  pages/clinician/  PatientList, PatientDetail, PlanEditor, ReferralCodes
  assets/fonts/ Atkinson Hyperlegible Next (OFL), self-hosted
```

## Adding an exercise

1. Add an entry to `src/data/exercises.js` (id, name, kind, perSide, tracking, instructions).
2. Add its pictogram to `FIGURES` in `src/components/Pictogram.jsx` (64-unit grid, round strokes).
3. Use its id in a plan (mock or real). The Today route line and Start button pick it up.

## Design rules (short version)

- Tokens are in `src/index.css` (`@theme`). Use them, not raw colours.
- Patient text is never below 20px (`text-body`); controls are at least 64px tall.
- One primary (mint) button per screen. Vermilion only for Stop / I feel unwell.
- Status is always written in words as well as shown by colour or shape.
