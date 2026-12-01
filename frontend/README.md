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

| Person | Switch with | Role | What you should see |
|---|---|---|---|
| Lee | `dev-clinician` | Head (also treats patients) | **Team** in the nav. Patients: Margaret; Walter and Ruth tagged "Not on care team" |
| Sam | `dev-sam` | Clinician | Patients: Walter only. No Team |
| Priya | `dev-priya` | Clinician | Patients: Ruth; Margaret tagged "View only". No Team |
| Margaret | `dev-margaret` | Patient (main clinician Lee, Priya view only) | Today; Settings > "Your care team": Lee and Priya |
| Walter | `dev-walter` | Patient (Sam's) | Today |
| Ruth | `dev-ruth` | Patient (Priya's) | Today |
| Jordan | `dev-jordan jordan@clinic.example` | Invited clinician, not joined yet | The invitation: "Lee invited you to join…" |
| Anyone else | any unlisted name, e.g. `dev-new` | No account | The patient "Enter your code" screen (try `DEMO2026`) |
| Someone you invite | `dev-<name> <the invited email>` | Invited clinician or head | The invitation for that email |

Lee's sign-in is `dev-clinician`, not `dev-lee` (it was named before the clinic existed), so `dev-lee` is
"anyone else".

### Things to try

| To see | Do this |
|---|---|
| A head | As Lee: Team page (members, roles, Jordan's open invitation). The only head can't be removed or made a clinician |
| A head not on the care team | As Lee, open Walter: read only, with **Add me to the care team**, which unlocks changes |
| View-only access | As Priya, open Margaret: notes work; Change plan, Acknowledge and the programme buttons are off, with a line saying why |
| Not on the care team | As Sam, Margaret isn't on the list (her page is "Patient not found") |
| Changing a care team | As Lee, open a patient > Care team > **Change care team**: add someone, set access, choose the main clinician |
| Unwell alerts | As Margaret, "I feel unwell": the uvicorn terminal logs an email to `lee@clinic.example` (her main clinician) |
| Accepting an invitation | `dev-as.sh dev-jordan jordan@clinic.example`: accept, check your details, land on an empty patient list |
| Inviting someone | As Lee, Team > Invite (e.g. Pat, `pat@clinic.example`), then `dev-as.sh dev-pat pat@clinic.example` |
| No invitation for an email | `dev-as.sh dev-nobody nobody@clinic.example`: the patient code screen, not an invitation |
| A patient's email invited | As Lee, invite `margaret@example.com`; then `dev-as.sh dev-margaret margaret@example.com` and go to `/clinician-invite`: "Use your work email" |
| Removing a clinician | As Lee, Team > Remove Sam > choose a new main clinician for Walter > Remove; then as Sam: "You're no longer part of a clinic" |
| A new clinic | `python -m backend.app.admin create-clinic --name "Birch Physio" --head-first-name Hana --head-email hana@birch.example` (repo root, after `source backend/.env`), then `dev-as.sh dev-hana hana@birch.example` and accept as head |

Some of these change the data (removing Sam, accepting invitations). `python -m backend.app.seed` adds back
what's missing but doesn't undo changes; for a clean start, drop and recreate the `movemint` database, then run
the migrations and the seed again.

### Without a backend (mock mode)

`npm run dev` with no `.env.local` (or `VITE_USE_MOCKS` unset). Data lives in the browser tab: open a new tab to
start over. Any 6 digits work as the email code.

| Person | Sign in with | Role |
|---|---|---|
| Lee | `lee@example.com` | Head; every mock patient's main clinician |
| Margaret | `margaret@example.com` | Patient |
| Jordan | `jordan@example.com`, at `/clinician-invite` | Invited clinician: makes an account and accepts |
| Anyone else | any other email, at `/clinician-invite` | No invitation found |

Sam and Priya are in Lee's clinic (Team page, care teams), but mock mode can't sign in as them.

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
| `previewBulkReminders(ids)`, `sendBulkReminders(ids)` | `POST /api/reminders/bulk/preview`, `POST /api/reminders/bulk` (clinicians; see Bulk reminders below) | mock unless `VITE_USE_MOCKS=false` |
| `addNote(patientId, body)` | `POST /api/patients/{id}/notes` (notes and plan history also come with the patient detail) | mock unless `VITE_USE_MOCKS=false` |
| `listReferralCodes()`, `createReferralCode(days)`, `expireReferralCode(code)` | `/api/referral-codes` | mock unless `VITE_USE_MOCKS=false` |
| `createInvite({firstName, email, daysValid})`, `resendInvite(code)` | `/api/invites` | mock unless `VITE_USE_MOCKS=false` |
| `lookupInvite(code)`, `redeemReferralCode({referralCode, birthYear?})` | `/api/invites/lookup`, `/api/me/referral-code` | mock unless `VITE_USE_MOCKS=false` |
| `getExerciseTrends(id, weeks)` | `GET /api/patients/{id}/exercise-trends?weeks=12` | mock unless `VITE_USE_MOCKS=false` |
| `getAlertEmail()`, `setAlertEmail(email)` | `GET`/`PUT /api/me/alert-email` (clinicians; 422 `invalid_email` for a bad address) | mock unless `VITE_USE_MOCKS=false` |
| `getMe()` | `GET /api/me` | mock unless `VITE_USE_MOCKS=false` |
| `signUpPatient()` | `POST /api/patients` | mock unless `VITE_USE_MOCKS=false` |
| `uploadSession(payload)` | `POST /api/sessions` (`backend/`) | mock unless `VITE_USE_MOCKS=false` |

To use the real backend, copy `.env.example` to `.env.local`, set `VITE_USE_MOCKS=false`, and start
the API from the repo root with `uvicorn backend.app.main:app --reload --port 8000` (see
`../backend/README.md`). Vite proxies `/api` to it; set `API_PROXY_TARGET` to point somewhere else.
Uploads need a signed-in patient: see Sign-in below.

## Live form feedback

The home camera session sends temporary sit-to-stand snapshots to the real authenticated
`POST /api/coaching` endpoint while exercising. It detects returned attempts independently of the
full-depth rep counter, so shallow attempts can receive coaching. One request is active at a time;
only the newest pending attempt is kept. The active request's classification and corrective cue are
retained while a retry waits. Completed, validated cues appear in the large status panel
and are spoken immediately using the existing browser fallback. Counts and safety prompts retain
priority. Pausing, stopping, feeling unwell, changing screens, or losing tracking cancels or discards
late feedback. The browser allows 60 seconds for the initial classification, followed by a separate
45 seconds for optional generated coaching. A slow or failed coaching cue does not invalidate a
classification or display a form-checking outage. A classification timeout keeps unchecked attempts
on hold and reports that movement checking took too long.

With mocks disabled, home sit-to-stand progress advances only when the backend classifies an attempt
as correct with no review flag. Detecting a stand-up does not increment the target or show a green
success. Incorrect attempts hold the count and display a persistent issue indicator; recording and
assessment continue so a later correct attempt can clear the hold and add one rep. Pause/resume does
not bypass the hold. Reference, unassessable, and unavailable results do not count as successes.
When there is no approved reference recording, the initial reference attempts are explicitly shown
as learning movements and do not count toward the target. Clinic baseline capture and mock mode keep
their local movement counters.

Use `VITE_USE_MOCKS=false`, sign in, and run `backend/` on port 8000. The backend needs a trained model,
three eligible reference reps, and a server-side `OPENAI_API_KEY` for generated corrective language
(see `backend/README.md`). Mock mode sends no poses and invents no form feedback. The clinician's
baseline recording screen remains a recording flow; live home coaching is enabled by `Session.jsx`.
The full-quality final recording still uploads when the set ends. Delivered cues and their latency
are saved in `liveSummary.coaching`. In the real home flow, model/network failures hold checked
progress; the camera, Stop, Pause, unwell control, and option to count by tapping remain available.

## Sign-in

Sign-up sends the browser's time zone, so "today" is the patient's own day (if the server doesn't know
that zone, sign-up goes ahead with Toronto). Settings shows the zone in plain words ("Eastern time
(Toronto, Ottawa)"), offers this computer's zone when it differs, and lets people pick a Canadian zone.

**There are no passwords.** Patients and clinicians sign in with a code sent to their email: 8 digits from Cognito at sign-in, 6 to confirm a new account or a changed email (the screens accept 6–8 at sign-in).

Signed out, people see Welcome → Sign in, or "I have a code" → one question per screen: code, first
name, year of birth, email, the 6-digit code from the email. Only the year of birth is asked
(age 18–120; a mistake is explained on that step), and clinicians see "About 78 (born 1948)" on the
patient page. Patients who joined before it was asked are invited on Today ("Add your year of birth",
below the plan) and add it in Settings, where anyone can also fix it. Clinicians can add or change it on
the patient page. Every change is audit-logged, so the patient sees who changed it. Then the referral code is redeemed
(`POST /api/patients`) and they land on Today. Someone with an account but no code yet (backend
`not_registered`) only gets the code, name and year steps. Help is open to everyone; signing out is in
Settings (and on Help for someone who hasn't entered their code yet).

After 15 minutes without use (`VITE_IDLE_MINUTES`) an "Are you still there?" dialog counts down 2 minutes,
then signs out. It never runs on `/session/...`, because people exercise away from the keyboard.

How sign-in works depends on the mode (`src/auth/providers.js`):

| Mode | When | Sign-in |
|---|---|---|
| mock | `VITE_USE_MOCKS` unset/true | Demo accounts: margaret@example.com, lee@example.com (clinician); code `DEMO2026`; `USED2026` and `OLD20260` show the errors; any 6 digits for every email code |
| dev | `VITE_USE_MOCKS=false` + `VITE_DEV_TOKEN` (+ optional `VITE_DEV_ID_TOKEN`) | One person at a time, set with `sh scripts/dev-as.sh <sub> [email]` (see "Run with the backend"; backend `AUTH_MODE=dev`); Sign in is one button, no email code. The ID token carries a verified email, for accepting a clinic invitation |
| cognito | `VITE_USE_MOCKS=false` + `VITE_COGNITO_REGION` + `VITE_COGNITO_CLIENT_ID` | The real user pool (not yet tried: the pool doesn't exist yet) |

Tokens are kept in sessionStorage (gone when the browser closes, never in the URL). Who the person is
always comes from `GET /api/me`.

**Signing in** (`pages/SignIn.jsx`): the email, then the code.
- Cognito `InitiateAuth` with `AuthFlow: "USER_AUTH"` and `PREFERRED_CHALLENGE: "EMAIL_OTP"` emails the
  code; `RespondToAuthChallenge` (`EMAIL_OTP`, `EMAIL_OTP_CODE`) checks it and returns the tokens.
- "Send a new code" starts again (a new session); "Use a different email" goes back.
- An email with no account isn't revealed: it goes to the code step, and the code doesn't match.
- A wrong code can be typed again. When the code stops working (the sign-in session ran out, or too
  many tries), it says to send a new one.
- Someone who made an account but never typed the joining code (`UserNotConfirmedException`) is sent a
  new joining code (`ResendConfirmationCode`) and carries on joining from the code step.
- Any other step Cognito asks for (MFA, a password) is refused in plain words; the pool shouldn't ask.

**Joining** (`pages/Join.jsx`): `SignUp` with no `Password`, then `ConfirmSignUp` with the emailed code.
`ConfirmSignUp` returns a session, and `InitiateAuth` (`USER_AUTH`) with that session signs them in without
a second code. Then the referral code is redeemed. If that sign-in fails (say the session ran out), the
screen says the account is ready and offers Sign in; signing in then asks only for the care team's code.

**Joining from an emailed invite** (`lib/invite.js`, `pages/Join.jsx`): the email's link is
`/join#invite=CODE`. The code is moved out of the address at once (so it isn't left in history on a shared
computer) into this tab's sessionStorage, and `POST /api/invites/lookup` says whether it can still be
used. If so, the code step is skipped and the first name is filled in: name, year of birth, email, the
code from the email, Today. If it ran out or was used, that's said straight away, with "Type a code
instead". Someone who already has an account signs in (Sign in comes back to `/join`) and gets one screen:
join this clinician's care team, with the year of birth only if it's missing. Redeeming sends the Cognito
ID token in `X-Id-Token`, so the API can check the invited email; a different email is told which address
the invite went to (masked). Mock invites: `JOIN2026` (for grace@example.com, a new patient) and
`BACK2026` (for margaret@example.com, who already has an account).

**For the cloud track** (see `docs/backend-handover.md`): passwordless sign-in needs the Essentials
feature plan, email sent through SES, `EMAIL_OTP` allowed as a first sign-in factor, MFA off, and an app
client with `ALLOW_USER_AUTH` and `ALLOW_REFRESH_TOKEN_AUTH`. Set the app client's sign-in session to
the longest allowed (15 minutes), so there's time to find the email.

## Settings

`/settings`, in the nav for patients and clinicians (Today, My Progress, **Settings**, Help /
Patients, Referral codes, **Settings**, Help). Help is back to being help: what to do if unwell, the
emergency contact, and a "Looking for settings?" link. Signed out, text size and colours stay on Help.

- **Patients:** daily reminder, text size and colours, time zone, name, year of birth, email, your
  information, sign out.
- **Clinicians:** unwell alert email, name, email, time zone (the times in their alert emails), text size
  and colours, sign out.
- No password or sign-in app sections: everyone signs in with an email code.
- **Your name** (everyone): `PUT /api/me/name`; everywhere the app shows it updates at once.
- **Your email** (everyone): the one they sign in with. Step 1, the new email: Cognito
  `UpdateUserAttributes` sends a 6-digit code to it. Step 2, the code: `VerifyUserAttribute`. Until the
  code is right, the old email is still the sign-in (needs the user pool's
  `AttributesRequireVerificationBeforeUpdate`; see `docs/backend-handover.md`). "Send the code again"
  calls `GetUserAttributeVerificationCode`. A taken email or a wrong code is said plainly. Not with the
  dev token. It says sign-in codes go to this email (and, until the change is confirmed, still to the
  old one). For clinicians, it says this isn't where unwell alerts go.
- **Unwell alerts** (clinicians): where "I feel unwell" emails go. Typed twice to catch typos. With
  none set, it says plainly that they won't be emailed. `GET`/`PUT /api/me/alert-email`.

## Prescriptions: sets, side, position, load, rest, days

Each plan item carries the clinician's prescription (backend "Prescriptions"); `lib/prescription.js`
turns it into words and into the parts of a session. Patients and the plan editor's preview use the
same words.

- **Today** shows only the exercises scheduled that day (the server decides). The route line says
  the amount ("2 sets of 10 times", "10 seconds" for one side only); the Start line adds side,
  position and load: "2 sets of 10 times · Left arm only · Sitting down · Use: Red band · about 8 minutes".
- **Sessions go part by part:** each set, and within a set each side (left, then right), or only the
  chosen side. The bar says "Set 1 of 2 · Left side". The done button says what's next ("Next: right
  side", "Next: set 2", "Finish").
- **Rest between sets:** a countdown (the clinician's `restSeconds`, or 30 s), then "Ready when you
  are". The next set never starts by itself: it starts on "I'm ready", which works sooner too. Pause
  holds the countdown; Stop keeps what was done; "I feel unwell" is always there. On camera, the
  screen says the camera is still on and nothing is recorded while resting.
- **Saved set by set:** `sets: [{ set, sides: [...] }]` plus `sides` (each side's total). The summary
  compares against every set ("5 of 6 times") and says "1 of 2 sets" when stopped early.
- **Camera:** each set is its own recording (count-in and calibration each time), uploaded with
  `set_index` and `side`. The result links to the first set's recording.
- **Plan editor:** per exercise, sets, rest (only with more than one set), days (all ticked = every
  day), and only what the exercise allows (`exercises/<id>.json`): side for exercises done on each
  side, position from its `positions`, and a load (free text with suggestions, optional kg) when
  `loads` is true. Changing the exercise drops choices the new one doesn't allow.
- **Patient page:** the plan and its history show the full prescription, e.g. "2 sets of 10 times ·
  Mon, Wed, Fri · 45 s rest".
- **Each exercise, last 12 weeks** (patient page, `components/clinician/ExerciseTrends.jsx`, from
  `getExerciseTrends()`): one bar chart per exercise of the most done in one set (on one side) each
  week, with a summary in words ("Most in one set: 12 times (week of Nov 23), from 8 in the week of
  Sep 14"). A week with nothing saved is a dashed gap, never a zero bar. Pointing at a week shows its
  numbers under the chart; "Show as table" has every week: sessions, sets, total, per set, most in
  one set, left and right for exercises done on each side, and load in kg when the clinician gave it.
- Mock mode: `?state=withSets` on Today previews two sets of arm raises and side leg raises on the left.
  Mock Today follows days of the week like the server: `?state=planChanged` puts arm raises on another
  day (so they aren't listed) and shows the plan-changed note.
- **"Your plan has changed"** on Today, above the plan, when the care team changed the plan (or set up
  the first one: "Your exercises are ready") and the change started in the last week: who changed it
  and from when ("Lee, your clinician, updated your exercises. The new plan started today."). "Got it"
  hides it on this device (`localStorage`); from `GET /api/today`'s `planChange`.

## Bulk reminders

On the patient list (`components/clinician/BulkReminder.jsx`), tick patients (the header box selects
everyone shown; with a search, only the matches), then **Send reminder…**. The check lists who will get
one and how ("Margaret, by email") and who won't and why: hasn't set up a daily reminder, a text reminder while texts are off, paused,
discharged, nothing left to do today, already had a reminder today, or no longer your patient. Nothing
is sent until **Yes, send N reminders**. Each patient gets their own daily reminder, by the channel and
to the address they chose; it counts as today's, so the scheduled one doesn't follow. The result says
how many went out; any that failed stay selected to try again. When the server's `NOTIFY_MODE` is
`off` or `log`, the check says nothing will reach patients. Every reminder is in the patient's access
history ("Sent a reminder"). Mock mode: Margaret, Harold and Priya have reminders, Ruth and Walter
don't, and Joan has done everything today.

## Camera exercise

### Possible fall check-in (prototype)

Home camera exercise subscribes to the existing MediaPipe stream using
`lib/pose/fallDetection.js`; no extra model, camera capture, or video upload is added.
It looks for rapid downward image-space hip travel (scaled by recent upright torso
length), a strongly tilted torso, and a lowered posture sustained for one second.
It runs only during active exercise, after calibration. It is disabled during
pauses, count-in, setup, rest, manual counting, and clinician baseline capture.
Missing/multiple/low-confidence poses or frame gaps over 500 ms clear the candidate;
tracking loss alone never confirms a fall. Being seen going down (hips below standing,
tipped over or foreshortened) and then not seen for 10 s does open the check-in, which
can be answered by voice from out of view (`lost_after_going_down` in `lib/pose/fallDetection.js`). World landmarks are hip-centred and
are not used as a global hip-height trajectory.

A detection stops counting and coaching and shows and speaks an “Are you okay?”
check-in. “I'm okay” ends the set early with the existing summary/upload flow.
The question is short and repeated every 30 seconds, held off for 8 seconds after the patient is heard
talking. The patient can press a button or say “I'm okay” or
“help” (`lib/speech/voiceAnswer.js`, the browser's speech recognition, listening only during the check-in
and paused while the app is talking; “not okay”, “hurt”, “no” and the like count as help). With
`?debugFall=1`, everything recognised is logged to the console as `[voice]` lines. The
microphone is requested when the patient presses “I'm ready” on the safety screen. Without speech
recognition (Firefox) or with the microphone blocked, the buttons and timer still work. Chrome and
Edge send the audio to their own speech service; nothing is recorded or sent to MoveMint.
“I need help” or no response within 90 seconds calls `POST /api/alerts/fall` and
stops the camera. Telling the emergency contact requires a separate, unchecked-by-default
opt-in on that session's safety screen; the "I feel unwell" preference is independent. The opt-in
says "email" (or "text" when texts are on and the contact has no email), and the check-in says the
same. It's offered only when the contact can be reached; otherwise the screen says to add their email
in Settings (`lib/contactChannel.js`).
Actual notifications use the backend's existing notification mode and outbox.
Failed report saves offer retry with the same event ID. Mock mode saves a local
report and explicitly reports that no real alert was sent.

**Evaluation** (`npm run fall:replay`; `scripts/fall-replay.js` replays recordings frame by frame
as the app would; `test/fallReplay.test.jsx` guards the results):

- Normal exercise: 24 recorded sit-to-stand sessions (20.6 min, `data/frontend/landing`):
  no fall flagged; the closest was a 1.1 s lean in the chair (lying limit 2 s).
- UR Fall Detection Dataset, front camera (`python -m data_pipeline.fall_videos --download
  --download-model`; CC BY-NC-SA 4.0, kept under the git-ignored `data/external/`): clips stop
  0.1–2 s after the person lands, so as recorded 6 of 30 falls are caught (fast drop). Continued
  10 s by repeating the last frame (the person stays down): 28 of 30, by fast drop (7, median
  0.9 s after landing), lying (4, 2.0 s) or out of view (17, 10.3 s). Missed: a fall ending
  sitting upright on the floor (looks like sitting in a chair), and one barely tracked.
- UR Fall everyday activities: none of the 24 that never lie down is flagged as recorded (one,
  bending over in a dark room and then untracked, is flagged when continued). 10 of the 16 that
  lie down on purpose are flagged: posture can't tell lying down from having fallen; the
  check-in resolves it.

The detector is a prototype, not a validated safety monitor. It may miss slow,
front/back, occluded or out-of-frame falls and can confuse other movements with
falls. Thresholds need evaluation with varied cameras and real exercise recordings,
including ordinary sitting, bending, incorrect reps and safe recorded fall datasets.
Do not ask participants to perform falls. MoveMint does not call emergency services.

Sit to stand can be done with the camera (the other exercises are counted by tapping until they
have a live counter). After the safety check and camera setup, `components/session/LiveSession.jsx`
runs the exercise; the logic is in `lib/session/liveSession.js` (no React, tested frame by frame).

- **Finding the spot:** a body outline follows the person left and right, dashed until they are in
  place, then solid. Anywhere across the picture is fine while the whole body is in view. One
  instruction at a time (`lib/pose/framing.js`): step back, come closer, step left/right, or change the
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
- **Walking doesn't count:** a stand-up counts when the feet stayed planted (leaning forward or back
  changes how big the torso looks, not where the feet are). When the feet aren't seen, it must end
  where it began, at the same size and place in the picture. Either way, not right up at the laptop;
  otherwise "Go back to your spot, so I can count". The
  pipeline checks each rep the same way (`data_pipeline/shared/rep_screen.py`): walking is kept but
  marked `moved_from_spot` and not usable. Neither tells a squat from a sit-to-stand.
- **Raised hands:** both hands held above the head for 1.5 s stop the session, as well as the Stop button
  (never instead of it). Lowering either hand carries on. The raised hands are left out of the recording.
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
  upload is tried again when Today opens (`lib/session/pendingUploads.js`). That's in memory only, so a
  recording still waiting when the tab closes is lost; the count and summary never are. The patient
  sees their live count, not the server's measures: those are for the care team.

Exercises not introduced in clinic yet (`status: "locked"` from `/api/today`) show on Today as
dashed stops with a lock and "In clinic first". They aren't counted in "X of N done" and are never
the next one to start. If nothing is ready, Today says the care team will show them first. Opening
one directly, or the server refusing its result (`needs_baseline`), shows "Your care team will show
you this one first". Preview in mock mode with `?state=someLocked` or `?state=newPatient`.

Not built yet: form feedback (step 7).

## Privacy and programme screens

**Patients, in Settings:**
- **Daily reminder:** one message a day at a chosen time (6 a.m. to 9 p.m.), by email. Text is offered
  only when `GET /api/me` says `smsEnabled`; a text reminder saved earlier asks for an email instead.
- **Your information:**
  - **Who has seen your information** (`/settings/history`): every look or change, in plain words, for
    example "Lee, your clinician, looked at your exercises and progress".
  - **Download my information:** everything as a JSON file.
  - **Delete my account** (`/settings/delete`): says what goes and what's kept, and needs a tick. It
    deletes the MoveMint data first, then the Cognito login (`DeleteUser`, with their own token),
    then shows Welcome with a message. If the first step fails, nothing is deleted.
- **Text size and colours** are saved to the account when signed in, and the account's choices apply
  at sign-in, so they follow the person to other computers.

**Patients, on Today:** a paused or discharged patient sees why, from the server, and nothing to start.
Preview in mock mode with `?state=paused`.

**Clinicians:**
- **Patient list:** "Up from 62%", "Down from 71%" or "Same as last week" under This week, as an arrow
  plus words. Paused and discharged patients are labelled.
- **Patient page:**
  - **Programme:** pause or discharge (each with an optional reason), resume, or move to another
    clinician. Each asks first. After a move, the patient leaves your list.
  - **Access history:** who opened or changed this patient's information. It loads only when opened,
    because opening it is recorded too.
  - **"Updated …"** shows when the page's data was read.

## "I feel unwell" alerts

- **The emergency contact page** has the contact's email (optional) and a switch: "Yes, email Daniel when
  I press 'I feel unwell'". It's off until the patient chooses it, and needs the email (unless texts are
  on, when it says "text" for a contact without one). The page shows the exact message that would be
  sent, and says nothing else about their health is sent. Help says whether the contact will be told.
- **The "Stop and sit down" screen** says exactly who was told, from each alert's status. For example:
  - "We emailed Lee, your clinician, ..."
  - "We sent Daniel an email ..." (or "a text", when that's how it went)
  - "We are still trying to tell Lee" when the email failed
  - "will see it, but they are not told right away" when nothing was sent

  It never claims someone was told when they weren't.
- **Mock mode** behaves as if sending is on and texts are off (`smsEnabled: false`).

## Clinician screens

Clinician accounts land on `/clinician/patients` (mock: lee@example.com, any 6 digits for the email code), with their
own nav: Patients, Referral codes, Settings, Help. Denser than the patient app (16px body, WCAG AA; see the
`clinician-dashboard-ux` skill).

- **Patients:** the list sorted by who needs attention, with the reason in words (felt unwell, no
  activity, low adherence, no plan); search by name and sort by column. An Age column shows "about 78"
  from the year of birth, or "Not given". **Invite a patient** emails a code from here (the same form as
  Referral codes, 14 days), for the first visit, before the patient has a page. **Waiting to join** lists
  invites not used yet, with Resend and Cancel; once someone joins, they move to the table.
- **Patient detail:** unwell reports, each saying what was sent: the email to the clinician and the
  email (or text) to the emergency contact, each sent, or not sent and why. The contact card shows their email too. Each has an Acknowledge button (the "Felt unwell" flag stays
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
- **Change plan:** exercises in order (move up/down, remove, add), targets, minutes, sets, side,
  position, load, rest and days (see "Prescriptions"), a start date (today or later), and a preview
  of what the patient will see.
- **Referral codes:** create (7–90 days), a large-print handout to copy or print, expire with a
  confirmation. Printing shows only the handout. **Invite by email:** first name and email (typed twice);
  the list shows each invite as Sent, Joined, Expired or Not sent, with Resend and Cancel, and Invite again
  once one has run out (the address is forgotten by then, so it's typed again).

Not built yet: patient age, bulk actions.

## Text size, colours and accessibility

**Text size and colours** (Settings when signed in; Help when signed out):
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
| `auth.test.jsx` | sign in with an email code, joining with a code, idle timeout, expired sign-in, the Cognito calls |
| `framing.test.jsx` | where to stand, laptop angle, the outline, the raised hand |
| `exercises.test.jsx` | the exercise registry and camera counters |
| `session.test.jsx` | an exercise session saving to `/api/results`, "I feel unwell" |
| `screens.test.jsx` | Help and the emergency contact, time zone, Progress |
| `settings.test.jsx` | Settings: nav, sections (no password or sign-in app), alert email; the `/api` calls |
| `clinician.test.jsx` | patient list, patient detail, plan editor, referral codes |
| `profile.test.jsx` | Settings: name, email (mock and Cognito), clinician time zone |
| `prescription.test.jsx` | prescriptions in words, Today, set-by-set sessions and rest, the plan editor's new fields |
| `trends.test.jsx` | each exercise over time: charts, words, table, gaps, axe, the real call |
| `prescription-camera.test.jsx` | camera sets uploaded with set_index, the plan editor's load and side |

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
  assets/fonts/      Atkinson Hyperlegible Next (OFL), self-hosted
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
