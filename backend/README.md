# MoveMint backend

FastAPI app for the patient and clinician web app. It runs locally with `uvicorn`, and in prod as one
container on EC2 (see "Running on the demo host (prod)"). How the code is organised: "Layout" and
"Backend structure: what we changed and what we kept". Decisions and
build order are in the "MoveMint backend: proposed decisions" doc.

Done so far:
- Step 1: `GET /api/health` and `GET`/`POST /api/sessions`, ported from `data_pipeline/demo/server.py` with the
  same responses. Uploads go through the local pipeline (`data_pipeline/frontend.py`).
- Step 2: Postgres tables and the first Alembic migration. Each processed upload is saved in the
  `sessions` table, so `GET /api/sessions` survives restarts.
- Step 3 (backend): sign-in with Cognito access tokens, roles, patient sign-up with a referral code,
  clinicians' referral codes, and the server setting `participant_id` on uploads. The frontend
  sign-in screens and idle timeout are on `movemint-frontend`.
- Step 4 (backend): the `patients` table (clinician, emergency contact, time zone; migration 0002) and
  the patient endpoints that replace the frontend mocks. See "Patient endpoints".
- Step 6 (backend): clinician endpoints (patient list by need for attention, patient detail, plan
  changes), a Lambda handler for migrations and admin tasks, and an optional CloudFront origin check.

## Run it locally

From the repo root, with Python 3.11+ (the pipeline parses `...Z` timestamps):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt

docker compose -f backend/docker-compose.yml up -d     # Postgres on localhost:5432
cp backend/.env.example backend/.env                    # then: set -a; source backend/.env; set +a

alembic -c backend/alembic.ini upgrade head            # create / update the tables
python -m backend.app.seed                              # a demo clinic (Lee, Sam, Priya), patients, code DEMO2026

uvicorn backend.app.main:app --reload --port 8000
```

Then the frontend against it, signed in as Margaret (the seed's other people: see "Clinics and care teams"):

```bash
TOKEN=$(python -m backend.app.dev_auth token dev-margaret)      # needs AUTH_MODE=dev (in .env)
printf "VITE_USE_MOCKS=false\nVITE_DEV_TOKEN=$TOKEN\n" > frontend/.env.local
cd frontend && npm run dev   # http://localhost:5174, proxies /api to http://127.0.0.1:8000
```

Dev tokens last 12 hours (`--hours` to change). Restart `npm run dev` after changing `.env.local`.

## Sign-in

Cognito handles accounts and sign-in (a code emailed each time: 6 digits at sign-up, 8 at sign-in; no passwords); the API only checks the access token on each request
(signature against Cognito's public keys, issuer, app client, `token_use=access`, expiry). It never
calls Cognito, so Lambda in the VPC needs no internet access for this. The user and their role come
from our `users` table, looked up by the token's `sub`.

| Endpoint | Who | What |
|---|---|---|
| `GET /api/me` | anyone signed in | `{id, role, first_name}`, and for patients `tier` (`free` or `care_team`) and `trainingConsent`; 403 `not_registered` if they haven't signed up |
| `POST /api/patients` | new Cognito account | `{referral_code, first_name, birth_year, timezone?}`: redeems the code, creates the patient with a random `participant_id`; `birth_year` is required (only the year, less identifying than a date of birth); an age under 18 or over 120 is 400 `invalid_birth_year` with a plain message, and nothing is created; `timezone` (the browser's IANA zone) defaults to `America/Toronto` |
| `POST /api/patients/self` | new Cognito account | a free account, no code: `{first_name, birth_year, timezone?, self_check: {red_flags, fallen_last_year, uses_walking_aid, stands_without_hands}, training_consent?}`. No care team; a starter plan chosen by the answers (`app/self_guided.py`), its exercises unlocked with `self_guided` baselines; coaching is heuristic only. A red flag is 422 `see_doctor_first` and nothing is created. At most 10 an hour from one address (429 `too_many_signups`, `app/ratelimit.py`) |
| `PUT /api/me/training-consent` | patient | `{trainingConsent}`: whether their recordings may be used to improve MoveMint (audit-logged) |
| `POST /api/referral-codes` | clinician | new 8-character code, `{days_valid}` 1–90, default 14 |
| `GET /api/referral-codes` | clinician | their codes with status (`active` / `redeemed` / `expired`) and patient |
| `POST /api/referral-codes/{code}/expire` | clinician | stop an unused code from working; for an invite, this is Cancel, and it forgets the address |
| `POST /api/invites` | clinician | `{first_name, email, days_valid?}`: a new code, emailed to that address with a link to `APP_URL/join#invite=<code>`. Returns the code like the list, with `invite {first_name, email, delivery, sent_at, sends}`. `delivery`: `sent`, `logged`, `not_sent` (`NOTIFY_MODE=off`) or `failed`; the code is made even if sending fails. 422 `invalid_email`; 503 `invites_not_configured` when `NOTIFY_MODE=aws` has no `APP_URL` |
| `POST /api/invites/{code}/resend` | clinician | the same code, emailed again; at most 5 sends (429 `too_many_sends`); 409 once used or expired |
| `POST /api/invites/lookup` | anyone (no sign-in) | `{code}` → `{status: active / used / expired, first_name, clinician}` (names only while active). For the Join screen; never redeems. A POST so the code stays out of addresses and logs |
| `POST /api/me/referral-code` | patient with an account | `{referral_code, birth_year?}`: join the code's clinician (discharged and coming back, or moving). The old clinician loses access; a discharged patient becomes active (a paused one stays paused). `birth_year` only if they never gave it (400 `birth_year_needed`). A free account becomes `care_team`; its starter plan and its exercises stay unlocked |
| `POST /api/sessions` | patient | upload; `participant_id` in the payload is replaced by theirs. Optional `set_index` (1–5) and `side` (`left` / `right` / `null`) say which set and side the recording is; anything else is a 422 before processing. May be gzipped (`Content-Encoding: gzip`): a minute of recording is about 5 MB of JSON, and Lambda takes at most 6 MB per request. Unpacked, it must still be under 100 MB |
| `GET /api/sessions` | signed in | patients see their own; clinicians see their own patients' |

Errors are `{"error": "<plain-language message>", "code": "<code>"}`. The frontend should switch on
`code`: `signed_out`, `expired` (session ended: show sign-in again), `invalid_token`, `not_registered`
(show the referral-code screen), `wrong_role`, `invalid_code`, `code_used`, `code_expired`,
`invite_wrong_email`.

**Email invites** (`app/invites.py`): an invite is a referral code with the patient's first name and
email attached, delivered by email instead of on paper (the printed handout still works for it).
- **The link** is `APP_URL/join#invite=<code>`. The code is after `#`, so it never reaches the server,
  CloudFront logs or the API in an address. Opening the link only fills in the Join form; nothing is
  redeemed until they finish, so mail scanners that open links (Outlook Safe Links) can't use it up.
- **Only the invited email can redeem it.** Access tokens carry no email, so the app sends the Cognito
  **ID token** in an `X-Id-Token` header when redeeming. The API checks its signature, issuer, audience
  (the app client), that its `sub` is the access token's, and `email_verified`. A different or missing
  email is 403 `invite_wrong_email`: "This invitation was sent to g•••@example.com. Use that email, or
  ask your care team for a new one." Plain codes don't need the header.
- **The email** names the clinician and the patient, a large Start button, the date it runs out and the
  code to type if the link won't open. Nothing about their health. Sent with `NOTIFY_MODE` (HTML and text).
- **Privacy:** the address is kept only while the invite can be used. It's cleared when the code is
  redeemed, cancelled, or runs out (listing codes does this, and so does the migrate handler's
  `{"command": "forget-invites"}`). The first name stays, so the list still says who it was for. The
  audit log records `invite.sent` / `invite.resent` with a masked address (`g•••@example.com`).
- Whether the email was opened isn't tracked: the clinician sees Sent, Joined or Expired.

Clinician accounts: create the user in Cognito with their email marked verified and no temporary
password (no invitation; they sign in with an email code), then
`python -m backend.app.admin add-clinician --first-name Lee --cognito-sub <their sub>`.

Locally, `AUTH_MODE=dev` swaps Cognito for a stand-in (`app/dev_auth.py`): a signing key in
`backend/.dev-keys/` (Git-ignored) and tokens shaped like Cognito's, checked by the same code.
`AUTH_MODE` defaults to `cognito`, so a deploy can't accept dev tokens by accident.

Not done yet (needs the cloud track): the Cognito user pool, app client and `patient`/`clinician`
groups in Terraform, with passwordless email-code sign-in and MFA off (see `docs/backend-handover.md`).
The API doesn't depend on the groups; roles come from the database.

Uploaded sessions go to the `FRONTEND_*` locations in `data_pipeline/envs/.env.configs.local`
(`data/frontend/`), or wherever `FRONTEND_LANDING_URI` / `FRONTEND_SILVER_URI` / `FRONTEND_GOLD_URI` point.

## Patient endpoints

All need a signed-in patient (clinicians get 403). Bodies and responses use the frontend's camelCase
names, so each call in `frontend/src/api/http.js` and its mock in `frontend/src/mocks/api.js` answer the same shape.
"Today" is the patient's calendar day in `patients.timezone` (default `America/Toronto`). Times are
ISO 8601 in UTC.

| Frontend mock | Endpoint | Notes |
|---|---|---|
| `getToday()` | `GET /api/today` | `{date, timezone, patient: {firstName}, plan: [{id, exerciseId, target, sets, side, position, load, restSeconds, daysOfWeek, minutes, status, result?}]}`, the mock's shape plus `id`, `date`, `timezone` and the prescription (see "Prescriptions"). Only the exercises scheduled for that day. `planChange`: the latest plan change that started in the last 7 days, `{id, startDate, changedAt, by: {firstName} or null, first}` (`first`: it was their first plan), else `null` |
| `saveExerciseResult(result)` | `POST /api/results` → 201 | Same body the mock gets (`exerciseId, kind, mode, target, sides, stoppedEarly, startedAt, endedAt, feeling`) plus `planIndex` (its place in **today's** list) **or** `planItemId`. Instead of `sides`, send `sets: [{set: 1, sides: [...]}, ...]` (numbered 1, 2, 3...); `sides` is then worked out as each side's total. For a plan item, the saved `target` is the prescription as it is now (`{reps or seconds, sets, side?, position?, load?, restSeconds?, daysOfWeek?}`), whatever the app sent. Camera results also send:<br>• `sessionId`: an upload of theirs, once it has gone through<br>• `recordingId`: the recording's own id. If the upload arrives first or later, it is linked to this result by that id<br>• `liveSummary`: `{version: 1, recordingId, calibrationMs, liveReps, reps: [{rep, atMs, durationMs}], feedback: [{atMs, text, tone}]}`, what the browser counted and said<br>Returns today's plan, updated, like the mock |
| `reportUnwell(report)` | `POST /api/alerts/unwell` → 201 | `{exerciseId?, planIndex?/planItemId?, sides?, note?}`. Always saved, even with a stale plan reference. Then alerts go out (below). Returns `{id, reportedAt, alertSent, alerts: [{to, channel, status, sentAt, error}], careTeam, emergencyContact}` |
| (new) | `GET`/`PUT`/`DELETE /api/me/emergency-contact` | `{name, phone, relationship?, email?, notifyWhenUnwell?}` or `null`; phone is 7–15 digits. `email` (migration `0022`) is where alerts to the contact go; left out or empty, they have none (422 `invalid_email` if it isn't one). `notifyWhenUnwell` is the patient's consent to tell the contact when they feel unwell. It's off for a new contact, left unchanged when not sent, and reset when the contact is removed. Turning it on needs a contact email while `NOTIFY_SMS=off` (422 `contact_email_needed`). The audit log masks the address |
| (new) | `GET`/`PUT /api/me/birth-year` | `{birthYear, age}`; `PUT {birthYear}` adds or changes it (for patients who joined before it was asked, or to fix a mistake). Same check as sign-up; audit-logged |
| (new) | `GET`/`PUT /api/me/timezone` | `{timezone}`: an IANA name such as `America/Toronto`. Changes which calendar day results count for; past results keep their exact times. Clinicians can use it too: theirs (`users.timezone`, migration `0014`; Toronto until chosen) is the zone their alert emails tell the time in |
| (new) | `PUT /api/me/name` | `{firstName}` (1–100 characters, spaces tidied) → like `GET /api/me`. Patients and clinicians; audit-logged (a patient's on their own record) |
| (new) | `GET /api/me/progress?days=28` | `days: [{date, planned, done, extra, unwell}]` oldest first, `totals` (adherence = done ÷ planned, `null` with nothing planned), `byExercise`, `lastActivityAt`. An exercise counts as planned only on its days of the week, and only from the day it was introduced in clinic (see Baselines); done on another day, it counts as `extra` |

Errors use the usual `{error, code}`: `unknown_plan_item`, `wrong_exercise`, `unknown_session`,
`invalid_request` (422).

**"I feel unwell" alerts** (`app/notify.py`):

`POST /api/alerts/fall` saves an **unconfirmed possible fall** in the same safety-report
store and outbox, with `details.kind = suspected_fall`. Body: `{eventId: UUID,
resolution: "requested_help" | "unanswered", notifyContact?: boolean, exerciseId?,
planItemId?}`. `notifyContact` defaults false and records the patient's separate
per-session opt-in; it does not inherit `notifyWhenUnwell`. The contact is reached by the
same rule as below; one who can't be reached is `skipped`, and the report is still saved. The
clinician email and the optional contact message identify a possible fall, never a
patient-reported unwell event or a confirmed injury. Repeated event IDs for the same patient return the existing report
and notification status without inserting or sending again. Patient-row locking
serializes concurrent retries in PostgreSQL. The report and outbox are committed
together; failed/pending sends use the existing `send-alerts` retry command.
Notification delivery still requires the configured sender; defaults send nothing.
Clinicians see a “Possible fall” attention flag and the check-in outcome in safety
reports, acknowledged through the existing report acknowledgement endpoint. No
schema migration is needed; event type and outcome use the existing JSON details.
- **Who is told:**
  - The patient's clinician, by email to `users.alert_email`. Clinicians set it themselves in
    Settings (`GET`/`PUT /api/me/alert-email`, `{email}`; patients get 403; a bad address gets 422
    `invalid_email`; each change is audit-logged with the old and new address). An admin can also set
    it with `admin add-clinician ... --email`; running that again updates it.
  - The emergency contact, only if the patient agreed (`notifyWhenUnwell`): by email when the contact
    has an address; else by text when `NOTIFY_SMS=on` and the number can be texted; else `skipped`.
- **What they're told:** the clinician's email says when it happened, during which exercise, the
  patient's note, the emergency contact's details, and to acknowledge it in MoveMint. The contact's
  message only says the patient reported feeling unwell, and when (an email also says why they got it).
- **How it's sent:** alerts are written to the `alerts` table (an outbox) and sent straight away. A
  sending failure never fails the report. The report waits for them, so each gets one quick try (2 s to
  connect, 3 s to read, no retries) and none starts after 4 seconds (`SEND_BUDGET`); those stay `pending`
  for `send-alerts`, which retries with longer timeouts. Invites and bulk reminders use the same quick
  sender; scheduled jobs use the patient one.
- **`NOTIFY_MODE`:**
  - `off` (default): recorded, nothing sent
  - `log`: written to the log
  - `aws`: SES email from `NOTIFY_FROM_EMAIL`, and SNS texts
- **`NOTIFY_SMS`:** `off` (default) or `on`. Off, nothing is ever texted: senders refuse texts, text
  reminders can't be chosen, and `GET /api/me` says `smsEnabled: false` so the app hides them.
- **Statuses:**
  - `sent`: handed to SES or SNS
  - `logged`: written to the log only
  - `pending`: off mode, or not tried yet
  - `failed`: tried and failed; retried later
  - `skipped`: no clinician email; a contact with no email (texts off); or a number that can't be
    texted (texts on). North American 10-digit numbers and `+` international numbers are textable.
- **`alertSent`** is `true` only if something was really `sent`.
- **Retries:** failed and pending alerts are retried by the migrate handler's
  `{"command": "send-alerts"}`, up to 5 tries and for 24 hours. Run it every few minutes on a schedule.
- **Clinicians:** each report in the patient detail lists its `alerts`.

**For the cloud track:**
- Verify the `NOTIFY_FROM_EMAIL` sender in SES, and request production access, or SES only sends to
  verified addresses.
- Allow `ses:SendEmail` for the Lambda role (`sns:Publish` only if `NOTIFY_SMS=on`).
- Give the Lambda (in the VPC) a route to SES (and SNS, with texts on): VPC endpoints or a NAT.
- Prod: `NOTIFY_MODE=aws`, `NOTIFY_SMS=off`, `NOTIFY_FROM_EMAIL=<verified SES sender>`. Emergency
  contacts are unverified addresses, so their emails need SES production access.
- Schedule `send-alerts` (every 5 minutes), `send-reminders` (every 15 minutes) and `forget-invites`
  (daily), for example with EventBridge rules invoking the migrate function.
- Set `APP_URL` to the app's public address, for the link in invites. CloudFront must forward the
  `X-Id-Token` header to the API (with `Authorization`).
- With `NOTIFY_SMS=on`, SMS in Canada may need an origination number registered in SNS.
- boto3 comes with the Lambda Python runtime; add it to the image if yours is custom.

`kind: "walk"` isn't accepted yet (the frontend registry allows it,
but no exercise uses it); it needs a `steps` target first.

## Clinics and care teams

Every clinician is in one clinic (`clinic_members`), as a `head` or a `clinician`; a clinic always has
at least one head. Each patient has a care team (`patient_care_team`): clinicians with `full` or `view`
access, exactly one of them the main clinician (full access, gets the unwell emails). `app/access.py`
decides every patient request:

| Who | Sees the patient | Adds notes | Changes plan, baselines, status; acknowledges unwell |
|---|---|---|---|
| On the care team, full access | ✓ | ✓ | ✓ |
| On the care team, view only | ✓ | ✓ | 403 `view_only` |
| A head of the patient's clinic, not on the care team | ✓ | 403 `not_on_care_team` | 403 `not_on_care_team` |
| Anyone else (another clinic, or not on the team) | 404 | 404 | 404 |

A clinician removed from their clinic keeps their sign-in but gets 403 `no_clinic` on every clinician
endpoint. A patient's clinic is their main clinician's clinic. A referral code belongs to its creator's
clinic and stops working if they leave it; redeeming one puts the patient on the creator's care team, as
main (switching clinicians with a new code replaces the old care team). The decisions behind this are in
`docs/backend-handover.md`, "Clinics and care teams".

Clinics are set up by MoveMint (`python -m backend.app.admin create-clinic`, see "Running on Lambda");
heads invite everyone else from the app. An invitation is matched to the verified email in the ID token
(`X-Id-Token`), so there's no Cognito console step and nothing secret in the emailed link.

| Endpoint | Who | What |
|---|---|---|
| `GET /api/me/clinician-invite` | signed in, no account yet | the invitation for their verified email: `{id, clinicName, invitedByFirstName (null: from MoveMint), role, firstName, status: open/expired, expiresAt}`, or `null` |
| `POST /api/me/clinician-invite/accept` | signed in, no account yet | become a clinician in that clinic (201, like `/api/me`); 404 `no_invite`, 409 `invite_expired`, 409 `use_work_email` (the sign-in already has an account, e.g. a patient's) |
| `GET /api/clinic` | clinician | `{id, name, myRole}` |
| `GET /api/clinic/members` | head | `[{id, firstName, role, joinedAt, mainPatients, totalPatients}]`, heads first |
| `PATCH /api/clinic/members/{userId}` | head | `{role}`; 409 `last_head` |
| `POST /api/clinic/members/{userId}/remove` | head | `{reassign: {patientId: newMainClinicianId}}` for each patient they're main for (400 `reassign_needed` with `patientIds` otherwise); takes them off every care team, expires their unused codes, cancels the invitations they sent; 409 `last_head` |
| `GET` / `POST /api/clinic/invites` | head | open invitations; `POST {firstName, email, role?}` (7 days) → 201; 409 `invite_open`, `patient_invite_open`, `already_member` |
| `POST /api/clinic/invites/{id}/resend`, `DELETE /api/clinic/invites/{id}` | head | send again (5 in all, then 429 `too_many_sends`); cancel (forgets the address) |
| `GET /api/patients/{id}/care-team` | view access | `[{clinicianId, firstName, access, isMain, addedAt}]`, main first |
| `PUT /api/patients/{id}/care-team` | head of the patient's clinic | the whole team, `[{clinicianId, access, isMain}]`: exactly one main, with full access, all in the clinic (400 `one_main_needed`, `main_needs_full_access`, `invalid_care_team`, `unknown_clinician`) |
| `POST /api/patients/{id}/care-team/me` | head of the patient's clinic | add themselves with full access |
| `GET /api/me/care-team` | patient | `[{firstName, isMain}]` |

Every change is in the audit log (`clinic.created`, `clinician.invited` / `invite_resent` /
`invite_cancelled` / `joined` / `role_changed` / `removed`, `care_team.added` / `removed` /
`access_changed` / `main_changed`), with ids only. Care-team changes are on the patient's own record,
so they show in their history.

The seed (`python -m backend.app.seed`) makes one demo clinic, "Maple Street Physio (demo)". Dev tokens
for each person: `python -m backend.app.dev_auth token <sub>`. How all synthetic app data is made:
[docs/synthetic-app-data.md](../docs/synthetic-app-data.md).

| sub | Who |
|---|---|
| `dev-clinician` | Lee, head; Margaret's main clinician |
| `dev-sam` | Sam, clinician; Walter's main clinician |
| `dev-priya` | Priya, clinician; Ruth's main clinician, and view only on Margaret |
| `dev-margaret`, `dev-walter`, `dev-ruth` | patients |

Plus an open invitation for Jordan (`jordan@clinic.example`) and the code `DEMO2026` (Lee's).

## Clinician endpoints

All need a signed-in clinician in a clinic, and show only the patients they can see (above): anyone
else's patient is a 404. camelCase, ISO 8601 times, patients' own calendar days.

| Endpoint | What |
|---|---|
| `GET /api/patients` | `{asOf, windowDays: 7, patients: [{id, firstName, birthYear, age, reasons, last7Days, lastActivityAt, lastUnwellAt, myAccess, mainClinicianId, ...}]}`, most urgent first; `myAccess` is `full`, `view` or `head` (a head not on the care team) |
| `GET /api/patients/{id}?days=28` | `patient` (with `birthYear` and `age`: this year minus the year of birth, so up to one more than it is before their birthday; both `null` for patients who joined before it was asked), `reasons`, `emergencyContact`, `plan: {today, current, upcoming}`, `progress` (same shape as `/api/me/progress`), last 20 `recentResults`, `unwellReports` and `notes`, last 10 `planHistory`, `myAccess`, `mainClinician` |
| `POST /api/patients/{id}/unwell-reports/{reportId}/acknowledge` | Mark a report as seen → `{report, unacknowledgedUnwell}`; repeating it keeps the first acknowledgement |
| `GET` / `POST /api/patients/{id}/notes` | Clinician notes, newest first; `POST {body}` (1–2000 characters) → 201. Add-only: no edit or delete, a correction is a new note |
| `GET /api/patients/{id}/baselines`, `.../baselines/history`, `POST .../baselines`, `POST .../baseline-sessions` | See "Baselines" below |
| `GET /api/patients/{id}/exercise-trends?weeks=12` | Each exercise week by week (1–52 weeks; Monday first, this week last; every week listed, empty ones with `sessions: 0` and null values): `{from, to, timezone, weeks, exercises: [{exerciseId, unit: reps or seconds, perSide, weeks: [{weekStart, sessions, sets, total, perSet, bestSet, sides: {left, right} or null, loadKg}]}]}`. `bestSet` is the most in one set on one side; `loadKg` the heaviest load prescribed that week, when given in kg; a result saved before set by set counts as one set. Current plan first, then anything else done. Audit-logged (`trends.viewed`); see `app/trends.py` |
| `PUT /api/patients/{id}/birth-year` | `{birthYear}` → `{birthYear, age}`: add or fix one of your patients' year of birth (same 18–120 check as sign-up, 400 `invalid_birth_year`). Audit-logged on the patient's record |
| `GET /api/patients/{id}/plan/history` | Every saved plan change, newest first: `{startDate, items, createdAt, author}` |
| `PUT /api/patients/{id}/plan` | `{items: [{exerciseId, target: {reps} or {seconds}, minutes, sets?, side?, position?, load?, restSeconds?, daysOfWeek?}], startDate?}` → the plan from `startDate` (default: the patient's today; never in the past, at most a year ahead). Each item comes back with its prescription and `order` (its place in the plan). See "Prescriptions" |

**Prescriptions** (`plan_items`, migration `0012`). What each exercise allows comes from its file in
`exercises/` (see `exercises/README.md`); anything else is a 422.

| Field | Values | Default |
|---|---|---|
| `target` | `{reps}` or `{seconds}`, matching the exercise's `kind`: **per set**, and per side for exercises done on each side | required |
| `sets` | 1–5 | 1 |
| `side` | `left` / `right` for exercises with `sides: "each"`; `null` = both sides | `null` |
| `position` | one of the exercise's `positions` (`seated`, `standing_with_support`, `standing`); `null` = not set | `null` |
| `load` | `{description, kg?}`: anything to hold or wear, in the clinician's words (1–60 characters, e.g. "Red band", "500 ml water bottle"); `kg` (up to 50) is optional, for charts. Only for exercises with `loads: true` | `null` |
| `restSeconds` | 0–300 between sets; `null` = the app's default (always `null` with one set) | `null` |
| `daysOfWeek` | e.g. `["mon", "wed", "fri"]`, stored Monday first; `null` (or all seven) = every day | `null` |

Plans made before 0012 read as 1 set, both sides, every day, nothing else set. An exercise stays on
its item when only its prescription changes from today (results keep the prescription they were
done against), and keeps its item from a later date when nothing changes. The column for `position`
is `body_position`, because `plan_items.position` was already the item's place in the plan.

`reasons`, most urgent first: `unwell` (an unwell report nobody has acknowledged yet, however old),
`needs_baseline` (an exercise in today's plan isn't introduced yet, so it's locked at home), then over the last 7 days `no_activity` (has a plan, did nothing), `low_adherence` (done ÷ planned
under 50%), `no_plan` (nothing planned today), and last `new` (joined under 30 days ago). While a
patient is `new`, `no_activity` and `low_adherence` aren't given: the adherence rules start after their first month. The list and detail also give `unacknowledgedUnwell`,
and each report its `acknowledgedAt` and `acknowledgedBy`. The list sorts by the most urgent reason, then the latest unwell report, then the longest
without activity.

Plan changes never rewrite the past. Unchanged items keep their row; starting today, an exercise
that stays keeps its row even if its target changes, so anything already done today stays done.
Dropped items end the day before; items that hadn't started are removed.

## Baselines: introduced in clinic first

A patient can't do an exercise at home until their clinician has introduced it in clinic and
approved a baseline. Normally this happens at the first visit, right after the patient signs up,
so they never see a locked exercise; the lock is the safety net.

- **Camera exercises** (`sit_to_stand` for now; `CAMERA_EXERCISES` in `app/baselines.py`): the
  clinician records the patient on their own computer. They upload it with
  `POST /api/patients/{id}/baseline-sessions`: the same payload as `/api/sessions`, saved as the
  patient's, `purpose = "baseline"`. The response is the usual summary plus
  `baselineCheck: {usableReps, needed: 3, ok}`, where `usableReps` counts reps the classifier can use as
  references (`reference_eligible`: calibration ok, full seated depth). It's stored on the session. The clinician then approves the recording they
  consider the patient's ideal with `POST /api/patients/{id}/baselines {exerciseId, sessionId, note?}`.
  It needs at least 3 of those reps, so an approved baseline always enables the classifier, or it's refused with `not_enough_reps`; to record again, just
  upload another.
- **Other exercises**: `POST /api/patients/{id}/baselines {exerciseId, note?}`, meaning "done
  together in clinic" (`method: "in_person"`). There's no recording until they get a camera counter.
- **Approving again** replaces the current baseline (`replacedAt`). Earlier ones are kept, in
  `GET /api/patients/{id}/baselines/history`.
- **Patients:** `/api/today` gives the exercise `status: "locked"` (never `next`) unless it's already
  done today. `POST /api/results` and `POST /api/sessions` for it return 403 `needs_baseline`.
  "I feel unwell" always works.
- **Clinicians:** `GET /api/patients/{id}/baselines` and the patient detail's `baselines` give each
  exercise in the plan (then any others) as `approved` or `needed`. The patient list gives the
  `needs_baseline` reason and `exercisesNeedingBaseline`.
- **Migration 0005** gives every exercise a patient had already done a `carried_over` baseline, so
  existing plans don't lock. The seed does the same for Margaret.

The patient detail's `recentResults[].measured` gives each rep's measures and its comparison with the
pipeline's baseline, as it was when the session was processed, or `null` if the upload hasn't arrived.

**Form references are wired into the pipeline.** Home uploads and live snapshots use the first
three eligible reps from the clinician-approved camera recording, in the same participant and
camera view. Rejected and replaced clinic recordings are excluded from processing history. A
carried-over or in-person introduction has no recording: in heuristic mode its sessions use the
heuristic fallback until the clinician records and approves a camera baseline (which replaces it);
LLM mode uses the first three eligible home reps.
If an approved recording is missing or has a different view, coaching waits for usable references;
it does not silently substitute an unapproved recording.

### Live form coaching

`POST /api/coaching` accepts the same authenticated, optionally gzipped landmark payload as
`POST /api/sessions`, but treats it as a temporary snapshot. It requires an active patient and an
introduced sit-to-stand exercise. It never creates a Session row or lands a partial set in history.
The server overwrites `participant_id`, selects history from that patient's saved sessions, and emits
NDJSON events: `snapshot` (local assessments), `rep_feedback` (a complete validated cue for the latest
attempt), and `complete`. A processing failure emits `error`. Previous reps in a cumulative snapshot
are not sent to the LLM again. Final `/api/sessions` uploads still save the full recording, with local
form assessments; the cues actually delivered are saved in the result's `liveSummary.coaching`.

Install `backend/requirements-dev.txt` for local development (it includes inference and coaching
packages). Set `FORM_MODEL_PATH` to a trusted trained `model.joblib`; the default remains the existing
`form-analysis-model/artifacts/kinecal-v4/model.joblib` (the 5 form features plus stance-width and
wrist-position changes from the reference reps, real reps plus synthetic faults;
`kinecal-v3` is the 5-feature version and `kinecal-v2` the 5-feature real-only version). Choose a pace-separated artifact after evaluation; no model is retrained or replaced automatically. Set `OPENAI_API_KEY` on the server (or in
`form-analysis-model/.env`). Never put this key in a Vite variable. Without a model, checked progress
stays on hold. A missing key affects generated coaching language; it does not disable the local
classifier. Incorrect attempts remain on hold until a later attempt passes classification.

For local geometric feedback, set `FORM_FEEDBACK_MODE=heuristic` in `form-analysis-model/.env`
and restart the backend. Process environment variables override this file. This disables LLM feedback
and model attribution, retaining the correctness classifier. Set `FORM_FAST_LIVE_ENABLED=true` in
the same file to process live reps in memory with cached calibration/reference features and incremental
uploads. It requires heuristic mode. Full session uploads still use the durable pipeline. Set it to
`false` to restore the original live preprocessing path.
Sit-to-stand is locked until a baseline is approved, like every exercise. If a session still has no usable
references (an in-person or carried-over baseline, or a different camera view), geometric checks determine
feedback and rep acceptance directly as a fallback. The baseline-relative classifier is skipped and no
probability is reported (`classifier_status: "skipped_missing_baseline"`). Standing camera
calibration and tracking-quality checks remain required. With usable references, classification remains active.
References come only from the clinician-approved camera recording; patients don't record their own.
The frontend uses the same stream and voice flow. `FORM_HEURISTIC_THRESHOLD=0.35` controls cue
sensitivity. After three selections for an issue, it is accommodated for the next
`FORM_HEURISTIC_ACCOMMODATION_REPS=5` completed reps. When all above-threshold issues are accommodated,
the frontend permits the rep to count while preserving the original classifier verdict. Set
`FORM_FEEDBACK_MODE=llm` to restore the existing behavior (the compatibility default when unset).
See [heuristic feedback](../form-analysis-heuristic/README.md) for formulas, per-issue thresholds,
tracking requirements, exercise extensions, and process-local adaptation limits.

The processor and LLM client pool are reused across requests. Durable recordings are measured once
per content/pipeline version; every snapshot rebuilds reference context. Changing snapshots and
their cache entries are deleted when the stream closes. `timings_s`, cache hit/miss counts, and
per-cue queue/API timings make delays observable without a live API benchmark.
The browser permits 60 seconds for classification and a separate 45 seconds for optional coaching
language. Logs distinguish `Coaching assessment ready` from `Coaching cue` and report failed cue
messages and HTTP status codes, without logging credentials. HTTP 200 on the streaming endpoint
only means the stream opened; it does not mean classification or language generation has finished.

Uvicorn supports incremental delivery. The current Mangum Lambda adapter buffers HTTP responses;
that deployment receives a completed stream per attempt, rather than individual early events.
True event-by-event delivery in AWS requires a streaming-capable serving path. This change does not
alter infrastructure. Requests still start during the set, so coaching no longer waits for set upload.

## Exercise coaching and deployment

Arm abduction and side leg raises use the same authenticated `/api/coaching/prepare`,
`/api/coaching` NDJSON stream and `/api/sessions` upload flow as sit-to-stand. The
browser runs MediaPipe and sends joint landmarks, never video. Local counters
identify completed attempts; the server's verdict or temporary accommodation
determines whether they count. Each set/side has its own recording and retries
reuse completed rep indices. The requested side is included in live snapshots.

Plans and stored sessions retain `arm_abduction`. Analysis resolves that ID to
`shoulder_abduction` using `data_pipeline/shared/gold_schema.py:EXERCISE_ALIASES`.
The old shoulder ID remains supported for existing recordings, but is hidden
from new plan choices with `catalog: false`. Camera settings and supported
positions come from the shared exercise JSON. Seated arm prescriptions use
tap-to-count because the current camera calibration requires standing. New
camera baselines are recorded standing. Clinician approval remains required.

Exercise weights are selected in `form-analysis-model/exercise_models.json`;
the defaults are `shoulder-abduction-cloud-v2` for arms and the REHAB24
`rehab24-side-leg-abduction-cloud-s2` artifact for legs. Set
`FORM_EXERCISE_MODEL_REGISTRY` to a mounted registry for a deployment, or override
individual paths with `SHOULDER_ABDUCTION_MODEL_PATH` and
`SIDE_LEG_RAISE_MODEL_PATH`. Registry-relative paths resolve against that registry's
folder. These are trusted server settings, never browser-supplied model paths.
Preparation reports the requested exercise's model readiness and canonical ID.
Artifact versions and exercise identity are checked when loading. Registration
and successful loading are technical checks; inspect the held-out report before
selecting an artifact for a release, especially the shoulder model's false alarms.

Build the streaming ASGI API from the repository root:

```sh
docker build -f backend/Dockerfile -t movemint-api .
docker run --rm -p 8000:8000 --env-file backend/.env \
  --mount type=volume,source=movemint-recordings,target=/data movemint-api
```

The image includes the registry, model weights, exercise files, pipelines and
heuristics; `.env` files, local keys and tests are excluded. Supply the existing
database/Cognito/voice settings through the deployment's environment or secrets.
Use `AUTH_MODE=cognito` in AWS. Run migrations separately as documented below.
Configure `VITE_USE_MOCKS=false` for the frontend and route `/api/*` on its origin
to this service. Keep response buffering disabled on the coaching route and
allow the existing request/time limits through the proxy. No browser URL or AWS
resource is embedded in the exercise code.

The container runs one Uvicorn worker. Initially deploy one service replica with
durable `/data` storage: approved reference recordings must survive restarts.
Contexts, retries and accommodation counters are process-local. Multiple replicas
require shared recording storage plus consistent session routing or shared state;
increasing worker/replica counts alone does not preserve coaching continuity.
This Dockerfile is a streaming alternative to the buffered Mangum handler; it
does not create an AWS service or change the existing Lambda deployment.

To add another exercise, add its shared JSON and counter module, canonical
pipeline segmentation/measurement support, model recipe and registry entry, and
heuristic registration. The API's exercise allowlist, frontend counter discovery,
model loader and streaming transport then use those registrations. Add a pipeline
alias only when the persisted application ID differs from the analysis ID.

## Audit log, reminders, patient lifecycle, display settings

**Audit log** (`app/audit.py`, table `audit_events`):
- **What's recorded:** every time a clinician opens a patient, their notes, plan history, baselines or
  access history; every list of patients or sessions; every change by anyone (plan, note, baseline,
  acknowledgement, clinic recording, referral codes, contact, time zone, reminder settings, each reminder a clinician sends, display settings,
  status, transfer, export, account deletion); unwell reports; admin commands.
- **Not recorded:** a patient reading their own Today or progress.
- **What each event holds:** who (id and role), whose data, the action (for example `patient.viewed`,
  with plain words in `ACTIONS`), when, and small ids. Never health details.
- **Never edited or deleted.** It survives account deletion: the ids are plain ids, not foreign keys.
- **Who can read it:**
  - `GET /api/patients/{id}/audit`: the patient's clinician. Reading it is itself recorded.
  - `GET /api/me/audit`: the patient, to see who looked at their information.

**Daily reminders** (`app/reminders.py`):
- `GET`/`PUT /api/me/reminder` `{enabled, time: "09:00", channel: "email"|"sms", destination}`.
  Phone numbers are stored as E.164.
- The migrate handler's `{"command": "send-reminders"}` sends what's due. Schedule it every 15 minutes.
- **When:** at most one a day, from the patient's time (in their time zone) up to 3 hours after it.
- **Only with something to do:** no reminder on a rest day, once everything is done, for locked
  exercises, or while paused or discharged.
- Uses `NOTIFY_MODE` like alerts; with it off, nothing is sent or marked sent. A failed send is tried
  again on the next run.
- With `NOTIFY_SMS=off`, `PUT` refuses `channel: "sms"` (422 `sms_disabled`), and a text reminder saved
  earlier is skipped (not deleted, and not marked sent).

**Bulk reminders** (`app/bulk_reminders.py`), from the clinician's patient list:
- `POST /api/reminders/bulk/preview` `{patientIds}`: who would get one (`willSend`, with channel) and who
  won't (`skipped`, with a reason). Sends nothing.
- `POST /api/reminders/bulk` `{patientIds}`: checks everyone again, sends, and returns each outcome
  (`sent` / `failed` / `not_sent` when `NOTIFY_MODE` is off) plus counts.
- **The patient's own daily reminder, sent now:** same message, their channel and address. Destinations
  are never returned to the clinician.
- **Skipped:** `no_reminder` (none set up), `sms_disabled` (a text reminder while `NOTIFY_SMS=off`), `paused`, `discharged`, `nothing_today`, `reminded_today`
  (their daily one or an earlier bulk send already went today), `not_found` (not this clinician's
  patient; no name given). Up to 500 ids per request.
- A sent one counts as today's, so the scheduled one doesn't follow. Each one tried is audited as
  `reminder.sent` with the channel and outcome.

**Patient lifecycle** (`app/lifecycle.py`):
- **Status:** `POST /api/patients/{id}/pause|resume|discharge` with an optional `{reason}`. Patients
  have `status` `active`/`paused`/`discharged`, with when and why.
- **Paused or discharged:**
  - `/api/today` returns `plan: []` and `programme: {status, message}`.
  - Results and uploads return 403 `programme_paused` / `programme_discharged`.
  - No reminders.
  - "I feel unwell" still works.
  - The clinician list puts them last with no reasons, unless there's an unacknowledged unwell report.
- **Moving a patient:** `GET /api/clinicians` lists the other clinicians, and
  `POST /api/patients/{id}/transfer {clinicianId}` moves the patient. The old clinician then gets a 404.
- **Export:** `GET /api/me/export` gives the patient everything as JSON: account, contact, reminder,
  plan, results, unwell reports with the alerts sent, baselines, camera-session summaries, clinician
  notes, plan changes, access history.
- **Deletion:** `DELETE /api/me {confirm: "DELETE"}` deletes the patient and all their rows. It works
  with or without database cascades, and the audit log is kept. It first deletes their stored
  recordings: `<landing>/<participant_id>/`, their processing-cache entries, every gold run made only from their sessions,
  and their debug summaries. If that fails it answers 503 `storage_delete_failed` and keeps the account,
  so trying again finishes the job. A run that also holds other people (made by hand with the pipeline
  CLI) is kept and logged. On S3 the backend role needs `s3:ListBucket` and `s3:DeleteObject` on those
  prefixes.
  - **Still needed:** the frontend deletes the Cognito login with the user's own token. On S3, the
    data buckets are versioned, so a delete leaves a delete marker and keeps the old versions; the
    frontend prefixes need a noncurrent-version expiry rule (or the deletion must remove versions)
    before deletion is complete there.

**Display settings:** `GET`/`PUT /api/me/display` `{textSize: standard|large|largest|null, contrast:
standard|high|null}`, for patients and clinicians. Only the fields sent change, and `null` means not
chosen. `/api/me` includes `display`, so the app can apply it at sign-in.

**Patient list trends:** each patient has `previous7Days` and a `trend` (`up`/`down`/`steady`, or
`null` without two weeks to compare). The trend is up or down when adherence moved by at least
10 points. The patient detail has `asOf` (when it was read).

## Coaching voice

`POST /api/speech` (anyone signed in) takes `{text}` (1–1500 characters) and returns `audio/mpeg`: the
line spoken by an Amazon Polly neural voice, a little slower than normal (SSML `prosody rate="90%"`).
The frontend (`frontend/src/lib/speech/speech.js`) plays it, and uses the browser's own voice instead when this
is off, slow (over 1.2 s), failing or blocked from playing, so coaching never goes silent. Counts and
the "I feel unwell" message never wait for the network.

- **Cache:** each clip is made once and kept in `SPEECH_CACHE_URI` (a folder, or `s3://bucket/prefix`),
  named by a SHA-256 of engine, voice, rate and text. The words never appear in a key or the log, and
  they're sent in the body so they never appear in request logs. A cache that fails only costs a fresh clip.
- **Errors:** 503 `speech_off` (`SPEECH_MODE=off`, the default: the frontend stops asking for this page
  load), 502 `speech_failed` (Polly failed or timed out), 422 for empty or too-long text.
- **Cost:** neural voices are about US$16 per million characters, and most lines repeat ("Hold.", counts,
  an exercise's instructions), so with the cache it's cents a month.

**For the cloud track:**
- Allow `polly:SynthesizeSpeech`, and `s3:GetObject`/`s3:PutObject` on the cache prefix, for the Lambda role.
- Polly has no gateway endpoint: the Lambda in the VPC needs a Polly interface endpoint
  (`com.amazonaws.<region>.polly`, roughly US$7 a month per AZ) or a NAT. Until then, leave
  `SPEECH_MODE=off`: everyone gets the browser's voice. The S3 cache goes through the existing gateway endpoint.

## Running on Lambda (not deployed)

Prod runs on EC2 instead (next section, `infra/DEPLOYMENT.md`). The Mangum handlers are kept so the same app
could run on Lambda:

- API: `backend.app.main.handler`.
- Admin tasks: a second function from the same image with `backend.app.migrate.handler`, invoked
  from the console or CLI only: `{"command": "upgrade"}` (default), `"current"`,
  `{"command": "create-clinic", "name": ..., "headFirstName": ..., "headEmail": ...}` (a clinic and an
  emailed invitation for its first head), `{"command": "invite-head", "clinicId": ..., "firstName": ...,
  "email": ...}` (a new head for a clinic left without one), `"list-clinics"`, and `"seed"` (only with
  `ALLOW_SEED=true`). The same as `python -m backend.app.admin create-clinic | invite-head | list-clinics`.
  `add-clinician` is gone. See `docs/backend-handover.md` for the rest of the deploy.

## Running on the demo host (prod)

The prod demo runs the API as one container on EC2 (`infra/containers/api`, `infra/modules/app`; steps in
`infra/DEPLOYMENT.md`). There is no admin Lambda there: the same commands run from a shell,
`python -m backend.app.migrate <command> '<json options>'`, printing JSON and exiting 1 on failure.
`seed-demo` (`{"clinicId": ...}`) adds fictional patients Margaret, Walter and Ruth with plans and two weeks
of tap-to-count results under the clinic's head, who must have accepted their invitation first. Their
Cognito subs are made up (`demo-...`), so nobody can sign in as them; running it again adds nothing.

## Settings

| Variable | Default | Used for |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://movemint:movemint@localhost:5432/movemint` | App database (also used by Alembic and the seed) |
| `TEST_DATABASE_URL` | same server, database `movemint_test` | Tests only; created automatically |
| `AUTH_MODE` | `cognito` | `dev` = local token stand-in |
| `COGNITO_REGION`, `COGNITO_USER_POOL_ID`, `COGNITO_APP_CLIENT_ID` | — | Which pool and app client to trust |
| `COGNITO_JWKS_FILE` | fetched from Cognito | Bundled public keys (for Lambda in the VPC) |
| `ORIGIN_SECRET` | unset (off) | When set, every request needs this value in `X-Origin-Secret` (CloudFront adds it), so a public function URL only answers CloudFront |
| `NOTIFY_MODE` | `off` | Unwell alerts: `off` (recorded only), `log` (written to the log), `aws` (SES + SNS) |
| `NOTIFY_FROM_EMAIL` | — | The SES-verified sender, for `NOTIFY_MODE=aws` |
| `NOTIFY_SMS` | `off` | `on` allows texts (SNS) to emergency contacts and for reminders; `off` sends everything by email |
| `APP_URL` | `http://localhost:5173` | The app's public address (no trailing slash), for the link in emailed invites. Required for invites with `NOTIFY_MODE=aws` |
| `SPEECH_MODE` | `off` | Coaching voice: `off` (the browser's voice) or `aws` (Polly) |
| `SPEECH_VOICE` | `Joanna` | A Polly voice for the engine, e.g. `Joanna`, `Matthew`, `Ruth`, `Stephen` |
| `SPEECH_ENGINE` | `neural` | `neural`, `generative` or `standard` |
| `SPEECH_CACHE_URI` | unset (no cache) | Where clips are kept: a folder or `s3://bucket/prefix` |
| `ALLOW_SEED` | unset | `true` lets the migrate handler's `seed` command run (dev only) |
| `FRONTEND_CONFIG` | `data_pipeline/envs/.env.configs.local` | `.env` file with the `FRONTEND_*` paths; `none` = environment only (Lambda) |
| `FRONTEND_*_URI` | from that file | Override landing / silver / gold locations (local paths or `s3://`) |

## Tables

| Table | What's in it |
|---|---|
| `users` | patients and clinicians; each patient gets a random `participant_id` (never their id or email) |
| `patients` | per patient: their main clinician (`clinician_id`, kept equal to the care team's main; to be dropped), emergency contact, time zone |
| `clinics` | a practice: id and name |
| `clinic_members` | a clinician in a clinic, `head` or `clinician`; removal sets `removed_at` (one active membership each) |
| `clinician_invites` | an emailed invitation to join a clinic; the address is kept only while it can be used |
| `patient_care_team` | who looks after a patient: `full` or `view` access, one `is_main` |
| `clinician_notes` | notes on a patient, with author and time; never edited or deleted |
| `plan_changes` | each saved plan change: author, time, start date, the plan as sent |
| `referral_codes` | codes a clinician creates and a patient redeems once, with the clinic the patient joins |
| `plan_items` | one exercise in a patient's plan: target reps *or* seconds (per set), minutes, active dates, and the prescription: sets, side, body_position, load, rest_seconds, days_of_week |
| `exercise_results` | what `saveExerciseResult()` sends: sides (totals), sets (set by set, when sent), mode, feeling, and `target`, the prescription it was done against. Camera results also have `session_id` (the upload), `recording_id` and `live_summary` |
| `unwell_reports` | what `reportUnwell()` sends |
| `alerts` | each email or text about an unwell report: recipient, channel, destination, the exact text, status, attempts, last error |
| `audit_events` | who viewed or changed whose data, and when (kept after accounts are deleted) |
| `sessions` | index of camera uploads; `set_index` and `side` when the app says; `summary` is the exact `POST /api/sessions` response; `purpose` home or baseline, `recorded_by` the clinician for baselines |
| `baselines` | an exercise introduced in clinic: method (camera, in_person, carried_over), the approved session, approver, `replaced_at` |

`exercise_id` is a plain string matching `frontend/src/data/exercises.js`.

## Changing the tables

1. Edit `app/models.py`.
2. `cd backend && alembic revision --autogenerate -m "what changed"`.
3. Read the new file in `migrations/versions/` before committing. Autogenerate misses some things
   (renames, enum or check-constraint changes, data moves); fix those by hand.
4. `alembic upgrade head`, then `pytest backend`. `test_models_match_migrations` fails if a model
   change has no migration.

## Tests

```bash
docker compose -f backend/docker-compose.yml up -d
pytest backend
```

Tests use a separate `movemint_test` database (created if missing), build it with the Alembic
migrations, and empty the tables after each test. They also run the real pipeline on synthetic
sessions in a temporary folder and call the Mangum handler with an API Gateway event. For a quick
run without Docker: `TEST_DATABASE_URL=sqlite:///test.db pytest backend` (Postgres is still the target).

## Layout

```
app/main.py              builds the app: settings, app.state, origin check, error handlers, routers; Mangum handler
app/core/paths.py        every folder the backend finds by location (exercises/, form-analysis-*, alembic.ini, .dev-keys)
app/core/clock.py        utcnow (tests move it with monkeypatch), as_utc, aware, day_bounds
app/core/schemas.py      CamelModel: request bodies in camelCase
app/core/responses.py    DemoJSONResponse: every response's JSON
app/config.py            settings from environment variables
app/db.py                engine, sessions, declarative base
app/models.py            the tables
app/auth.py              access-token checks (Cognito, or the dev stand-in)
app/deps.py              database session, signed-in user, role checks, ApiError
app/access.py            which patients a clinician can reach and what they can do there

Routers (one per area; each module's docstring lists its endpoints)
app/accounts.py          /api/me, patient and free sign-up, referral codes, display settings
app/invites.py           emailing a referral code to a patient, and the Join screen's lookup
app/clinician_invites.py inviting a clinician to a clinic by email
app/clinic_api.py        the clinic's team and each patient's care team
app/patient_api.py       today, results, unwell reports, emergency contact, progress
app/clinician_api.py     patient list, patient detail, plan changes
app/baseline_api.py      clinician baseline endpoints (the recording upload is in sessions_api.py)
app/sessions_api.py      session uploads, the session list, live coaching, clinic baseline recordings
app/trends.py            each exercise over time, week by week, for the patient page
app/birth_year.py        year of birth: the sign-up check, and changing it later
app/audit.py             the audit log and its endpoints
app/reminders.py         daily reminders: settings and sending
app/bulk_reminders.py    reminders a clinician sends now to patients picked on the list
app/lifecycle.py         pause / resume / discharge, transfer, patient export and deletion
app/speech.py            the coaching voice: text to MP3 with Polly, cached

Logic shared by the routers
app/exercises.py         the exercise registry (../exercises/*.json): checked at start-up; plans only use these
app/baselines.py         baseline rules (3 usable reps, camera exercises, locking)
app/sessions.py          land -> silver -> gold for an upload, and the summary it returns
app/live_inference.py    in-memory live assessment
app/reference_capture.py the reference check a clinic baseline recording must pass
app/coaching.py          loads the form-analysis model (load_analysis, used by the image's smoke test)
app/notify.py            unwell alerts: who is told, the messages, senders (off / log / aws), retries
app/self_guided.py       free accounts: the sign-up self-check and the starter plan it chooses
app/ratelimit.py         per-address limit on free sign-ups (in memory: one worker)
app/users_admin.py       inventory, seed-users, remove-user for the demo host

Command line (python -m backend.app.<name>)
app/migrate.py           migrations, scheduled jobs (send-alerts, send-reminders, forget-invites) and admin commands
app/admin.py             create-clinic, invite-head, list-clinics
app/seed.py              dev data (Margaret with clinician Lee and emergency contact Daniel, code DEMO2026)
app/dev_auth.py          local Cognito stand-in: python -m backend.app.dev_auth token <sub>
migrations/              Alembic migrations
tests/
```

## Backend structure: what we changed and what we kept

**Changed**

| Change | Why |
|---|---|
| File paths are set once, in `core/paths.py`, instead of each file building its own with `Path(__file__).parents[n]` | A file that moved used to point at the wrong folder without any error. `tests/test_paths.py` checks that each path exists |
| Shared helpers (`CamelModel`, the clock) moved out of `patient_api` and `accounts` into `core/` | Modules no longer import these from routers, and the API has one `utcnow()` instead of two (the command-line scripts `seed`, `migrate` and `users_admin` still read the system clock). Tests move time with `monkeypatch.setattr(clock, "utcnow", ...)` |
| The session upload and live-coaching endpoints moved out of `create_app()` into `sessions_api.py` | `main.py` only builds the app and connects the routers |

**Kept on purpose**

| Kept | Why | When we'd change it |
|---|---|---|
| Deployment paths: `backend.app.main:app`, `python -m backend.app.migrate <command>`, `coaching.load_analysis` | The Dockerfiles, deploy script, systemd timers and `demo_users.py` call them by name | Only together with an `infra/` change |
| One module per feature, with the routers still at the top of `backend/app/` | Moving every router means updating the many tests that patch functions by module, in a deployed app, for little gain at this size | When more people work on the backend at once: a `routers/` and `services/` split |
| `models.py` as one file | 491 lines, readable as is; splitting it risks Alembic losing track of tables | If it keeps growing |
| Responses built by `*_view()` functions rather than `response_model` | A `response_model` drops any key it doesn't declare, which could silently break the frontend | Add response schemas one endpoint at a time, checked against the frontend's mocks |
| The API runs as one container on EC2, not on Lambda (the Mangum handler is kept but not deployed) | Live coaching keeps model and reference context in memory between requests, streams cues back as they're made, and uploads run the pose pipeline in the request (about 5 MB of JSON a minute, over Lambda's 6 MB request limit for longer sessions). All of that needs one long-running process | If uploads move to S3 with a background worker and live coaching keeps its context outside the process |
| Sync endpoints, one uvicorn worker, live coaching state and rate limits in memory | Rewriting this changes behaviour, not just structure | When running more than one worker or server |

