# MoveMint backend: handover to the cloud track

> Historical (2026-11-22). The Lambda deployment described here was never built: prod runs the API as one
> container on EC2, see `infra/DEPLOYMENT.md`. Current code layout: `backend/README.md`, "Layout".

2026-11-22 · Emily (backend track). Shared copy of the Claude doc
[MoveMint backend: handover to the cloud track](https://claude.ai/artifact/8P4qU9sRXb9fexWjRzsi8H);
edit this file through pull requests. The Terraform it describes lives in `infra/`.

## Summary

The backend (`backend/`, build steps 1–5 of the decisions doc) runs locally and is ready for a dev deploy, except for camera session uploads. We need four things from the cloud track: a Cognito user pool and app client, an Aurora Serverless v2 Postgres database, the API on Lambda behind the frontend's CloudFront domain, and a way to run database migrations.

- **Ready:** sign-in and roles, referral codes, today's plan, saving results, unwell reports, emergency contact, progress. 109 tests pass (`pytest backend`); run them against local Postgres before the first deploy.
- **Not ready for Lambda:** `POST /api/sessions` still runs the pose pipeline inside the request and writes a debug file to local disk. Build step 5 (uploads to S3, then Step Functions) replaces it, so leave it unused in dev.
- **No NAT gateway needed:** the API never calls Cognito, Step Functions or the internet at runtime, as long as Cognito's public keys are bundled in the image.
- **Region:** `us-east-2`, the same as the existing pipeline infrastructure.

## What the backend is

One FastAPI app that runs unchanged under `uvicorn` locally and on Lambda through Mangum.

- **Lambda handler:** `backend.app.main.handler` (Mangum, lifespan off). The app builds its database connection and token checker on first use, so a cold start does no network calls.
- **Code it needs:** `backend/`, `data_pipeline/` and `exercises/` (the exercise registry, JSON) (the session endpoints import the pipeline). Both are imported from the repo root, as `backend.app...` and `data_pipeline...`.
- **Endpoints:** all under `/api/*`. The full list and request shapes are in `backend/README.md`.
- **Errors:** JSON `{error, code}`. The frontend relies on real 401, 403 and 404 responses reaching the browser, which matters for CloudFront (see Frontend and CloudFront).

## Container image

Use the AWS Lambda Python 3.12 base image, built from the repo root. The root `.dockerignore` ignores everything except an allowlist, so add `!backend/`, `!backend/**`, `!exercises/`, `!exercises/**` and `!cognito-jwks.json` to it (its `**/tests` rule already keeps tests out). A sketch, not yet built or tested:

```dockerfile
FROM public.ecr.aws/lambda/python:3.12
COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY backend/__init__.py backend/alembic.ini ${LAMBDA_TASK_ROOT}/backend/
COPY backend/app ${LAMBDA_TASK_ROOT}/backend/app
COPY backend/migrations ${LAMBDA_TASK_ROOT}/backend/migrations
COPY data_pipeline ${LAMBDA_TASK_ROOT}/data_pipeline
# The exercise registry, read at start-up (backend/app/exercises.py)
COPY exercises ${LAMBDA_TASK_ROOT}/exercises
# Cognito's public keys, downloaded at build time (see Cognito)
COPY cognito-jwks.json ${LAMBDA_TASK_ROOT}/backend/cognito-jwks.json
CMD ["backend.app.main.handler"]
```

- **Dependencies:** `backend/requirements.txt` only (FastAPI, Mangum, SQLAlchemy, Alembic, psycopg, PyJWT, tzdata, plus pyarrow, numpy and scipy for the pipeline). Not `backend/requirements-dev.txt`, and not the root `requirements.txt` (MediaPipe and the training libraries).
- **Architecture:** arm64 is cheaper, and every dependency has arm64 wheels. Build the image for the same architecture as the function.
- **Size and cold starts:** pyarrow, numpy and scipy add a few hundred MB and load at import. That's fine for dev; if cold starts hurt, the backend track can load the pipeline only inside the session endpoints.

## Lambda environment variables

Everything is read from the environment; nothing is hard-coded per environment.

| Variable | Dev value | Notes |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://<user>:<password>@<aurora endpoint>:5432/movemint` | The driver prefix must be `postgresql+psycopg`. Contains the password: see Open questions |
| `AUTH_MODE` | `cognito` | Also the default. Never `dev` on AWS: `dev` trusts a local test key |
| `COGNITO_REGION` | `us-east-2` | |
| `COGNITO_USER_POOL_ID` | from Terraform | e.g. `us-east-2_AbCdEf123` |
| `COGNITO_APP_CLIENT_ID` | from Terraform | The public app client below |
| `COGNITO_JWKS_FILE` | `/var/task/backend/cognito-jwks.json` | Required in the VPC. Without it the API tries to download the keys, which times out with no NAT |
| `FRONTEND_CONFIG` | `none` | Read only the environment, not the local `.env` file |
| `FRONTEND_LANDING_URI`, `FRONTEND_SILVER_URI`, `FRONTEND_GOLD_URI` | `s3://<bucket>/frontend/landing` etc. | Used only by the session endpoints; see Open questions |

Optional: `SPEECH_MODE=aws` with `SPEECH_CACHE_URI=s3://<bucket>/speech` for the Polly coaching voice (needs the Polly endpoint below; off, the app uses the browser's voice), `ORIGIN_SECRET` (see Frontend and CloudFront), `APP_URL` (the app's public address, for the link in emailed invites; needed for invites once `NOTIFY_MODE=aws`), `NOTIFY_MODE=aws` with `NOTIFY_FROM_EMAIL=<verified SES sender>` and `NOTIFY_SMS=off` (alerts and reminders by email only; nothing is texted), and `ALLOW_SEED=true` on the migrate function in dev only. Not used on AWS: `DEV_KEYS_DIR`, `TEST_DATABASE_URL`.

## Cognito

One user pool and one public app client. The frontend talks to Cognito directly for sign-up and sign-in; the API only checks the access tokens.

**User pool**

- Email is the username; people sign up themselves (the app calls `SignUp`). A Cognito account alone gets no access: the API only makes someone a patient after they redeem a clinician's referral code.
- **No passwords.** Everyone, patients and clinicians, signs in with a 6-digit code emailed to them (passwordless sign-in with email one-time passwords). This needs:
  - The **Essentials** feature plan (Terraform `user_pool_tier = "ESSENTIALS"`).
  - Email sent through **SES**, not Cognito's built-in sender (`email_configuration` with `email_sending_account = "DEVELOPER"` and a verified SES identity). Sign-in itself now depends on these emails arriving, so request SES production access before real users; in the SES sandbox, mail only reaches verified addresses.
  - `EMAIL_OTP` allowed as a first sign-in factor (`sign_in_policy { allowed_first_auth_factors = ["EMAIL_OTP"] }`). Leave out `PASSWORD` so nobody can sign in with one.
  - Sign-up without a password: the app calls `SignUp` with no `Password`.
- Verify email with a 6-digit code (not a link) at sign-up. The app then signs the person in with the session `ConfirmSignUp` returns, so joining needs only one code.
- Account recovery: there's nothing to recover; someone who loses access to their email gets it changed by an admin (`AdminUpdateUserAttributes`, with `email_verified=true`).
- Prevent user-existence errors: on.
- No groups are needed. The API takes roles (patient, clinician, clinic head) from its own database and never reads groups.
- MFA: **off** (`mfa_configuration = "OFF"`). Not `OPTIONAL`: the app only handles the email code, and an account with another factor set up would be asked for it. Passwordless factors can't be allowed while MFA is required anyway.
- **Changing email** (Settings): set `AttributesRequireVerificationBeforeUpdate = ["email"]` (Terraform `user_attribute_update_settings`), so the old email stays the sign-in until the code sent to the new one is typed. Without it, Cognito switches at once to an unconfirmed email.

**App client**

- No client secret (it runs in the browser).
- Auth flows: `ALLOW_USER_AUTH` (choice-based sign-in, used for the email code) and `ALLOW_REFRESH_TOKEN_AUTH`. Not `ALLOW_USER_PASSWORD_AUTH`.
- Authentication flow session duration: 15 minutes (the most allowed; the default is 3). The email code only works within it, and older adults may need time to find the email.
- Token lifetimes (suggested): access token 60 minutes, refresh token 12 hours. The app also signs people out after 15 minutes without use and keeps tokens only until the browser closes.

**Public keys for the API image:** download `https://cognito-idp.us-east-2.amazonaws.com/<pool id>/.well-known/jwks.json` into `cognito-jwks.json` when building the image. Cognito rarely rotates these keys, but if it does, sign-in fails until the image is rebuilt.

**Clinician accounts:** created by invite, never in the Cognito console. See Clinics and care teams.

## Clinics and care teams

Agreed 2026-11-28 by the backend track; built in migrations `0018` and `0019`. The endpoints are listed in `backend/README.md`, "Clinics and care teams".

**Setting up a clinic**

1. Someone at MoveMint runs `create-clinic` (admin command, or the migrate Lambda). It creates the clinic and emails an invite to its first head. `list-clinics` shows each clinic's id.
2. The head opens the emailed link (`APP_URL/clinician-invite`) and signs up in the app like anyone else. No Cognito console step and no Cognito groups: the API takes roles only from its database.
3. The head invites the clinic's other clinicians from the app.
4. If a clinic has no head who can sign in (the only head left or lost their email), MoveMint runs `invite-head` to invite a new one.

Invite emails need `NOTIFY_MODE=aws` and `APP_URL`. While SES is in the sandbox, every invited email address must be a verified SES identity.

**Clinic structure**

1. A clinician belongs to one clinic. The tables could allow more later; the app doesn't.
2. A clinic can have more than one head and always has at least one.
3. Head is extra permissions on top of being a clinician. Heads can treat patients too.

**Who sees which patients**

4. Clinicians see only the patients on their care team. Heads see every patient in their clinic.
5. To change anything for a patient, a head first adds themselves to that patient's care team, so the record shows who was involved in their care.
6. A clinician in another clinic gets 404 for a patient, not 403, so they can't tell whether the patient exists.
7. A clinician with no active clinic (for example, after being removed) gets no access and sees "You're no longer part of a clinic."

**Access levels**

| Action | Full | View only | Head, not on the care team |
| --- | --- | --- | --- |
| See progress, history, notes | ✓ | ✓ | ✓ |
| Write notes | ✓ | ✓ | ✗ |
| Change the plan, approve baselines, pause or discharge | ✓ | ✗ | ✗ |
| Acknowledge "I feel unwell" | ✓ | ✗ | ✗ |
| Change the care team | heads only | heads only | ✓ |

Notes can't be edited or deleted and show who wrote them, so a covering clinician can add one. Acknowledging clears the patient's flag, so only someone with full access can.

**Alerts**

8. "I feel unwell" emails go only to the patient's main clinician. Each patient has exactly one, and they always have full access.
9. A retried alert goes to whoever is the main clinician at the time of the retry.
10. If nobody acknowledges a report, no one else is told. See Open questions.

**Invites and referral codes**

11. Only heads invite clinicians. An invite lasts 7 days and can be resent, with the same resend limit as patient invites.
12. The invite is matched to the person's verified sign-in email (the `X-Id-Token` header). The emailed link opens the normal sign-in page and carries no token.
13. The patient-email check happens on accepting, not on sending, because the database doesn't store patient emails. If the sign-in already belongs to a patient or a clinician, the app refuses: "Use your work email."
14. One email can't have an open clinician invite and an open patient invite at once. If both exist, the clinician invite wins.
15. Any clinician can create referral codes. A patient who redeems one joins the clinic with the code's creator as main clinician.

**Removing a clinician**

16. The head picks a new main clinician for each of their patients before the removal goes through.
17. Removal cancels their unused referral codes and pending invites.
18. Their notes and approvals keep their name: the membership is marked removed, not deleted.

**Patients**

19. Patients see their care team by first name (Settings or Help).
20. A care-team change shows in the patient's history, with no email.

**Existing data**

21. Migration `0018` makes each existing clinician head of their own one-person clinic, and their patients' main clinician.
22. `seed.py` builds one demo clinic, "Maple Street Physio (demo)": head Lee, clinicians Sam and Priya, patients split between them.
23. `add-clinician` stops working once `0018` ships: it would create a clinician with no clinic. Use `create-clinic` or a head's invite.

## Database

Aurora PostgreSQL Serverless v2 with scale to zero, as the decisions doc says; local development uses Postgres 17 in Docker, so pick a 17.x engine version if Aurora offers one.

- **Database name:** `movemint`. One database user for the app is enough in dev.
- **Schema:** created only by Alembic migrations (`backend/migrations/`, currently `0001` and `0002`), never by hand. Run `alembic -c backend/alembic.ini upgrade head` with `DATABASE_URL` set, before the first deploy and after any deploy that adds a migration.
- **Seed data:** `python -m backend.app.seed` adds fictional Margaret, clinician Lee and the referral code `DEMO2026`. Fine for dev, never for production.
- **Waking up:** after an idle pause, the first request waits while Aurora resumes. The app reconnects on its own (`pool_pre_ping`), so set the Lambda timeout to at least 30 seconds.
- **Connections:** each warm Lambda keeps a small connection pool. In dev that's fine; with many concurrent Lambdas, consider RDS Proxy later.

## IAM and networking

The API Lambda runs in the VPC's private subnets so it can reach Aurora, and needs no internet access.

```mermaid
flowchart TB
  browser[Browser] -- "sign-up, sign-in" --> cognito[Cognito user pool]
  browser -- "app pages and /api/*" --> cf[CloudFront]
  cf -- "/*" --> app[App files in S3]
  cf -- "/api/*" --> front[API Gateway or function URL]
  subgraph vpc["VPC, private subnets (no NAT gateway, no internet access)"]
    lambda["API Lambda (FastAPI)<br/>checks tokens with Cognito keys bundled in its image"]
    endpoint[S3 gateway endpoint]
    aurora[Aurora Postgres]
    lambda -- "S3 files" --> endpoint
    lambda -- "5432" --> aurora
  end
  front --> lambda
  endpoint --> data[S3 session data]
```

Sign-up and sign-in go from the browser straight to Cognito. The API Lambda never calls Cognito: it checks tokens against keys bundled in its image, so nothing inside the VPC needs the internet.

| Permission | Why |
| --- | --- |
| `AWSLambdaVPCAccessExecutionRole` (managed) | Network interfaces in the VPC, and CloudWatch logs |
| `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`, `s3:ListBucket` on the frontend landing, silver and gold prefixes only | The session endpoints (once they run on Lambda); delete is for account deletion |
| `polly:SynthesizeSpeech`; `s3:GetObject`, `s3:PutObject` on the `speech/` prefix | Only with `SPEECH_MODE=aws`: the coaching voice and its clip cache |
| `ses:SendEmail` | Only with `NOTIFY_MODE=aws`: alerts, reminders and invites. No `sns:Publish` while `NOTIFY_SMS=off` |
| Nothing for Cognito or Step Functions | The API never calls either |

- **Security groups:** the Lambda's group may reach the Aurora group on port 5432; Aurora accepts 5432 only from that group.
- **S3:** through the existing gateway endpoint in `infra/modules/network` (free).
- **No NAT gateway and no interface endpoints:** keep it that way. The bundled Cognito keys, and starting Step Functions from S3 upload events (build step 5), are what make this possible.
- **Coaching voice (`SPEECH_MODE=aws`):** the one exception. Polly has no gateway endpoint, so it needs a Polly interface endpoint (`com.amazonaws.<region>.polly`, about US$7 a month per AZ) in the Lambda's subnets. Without it, keep `SPEECH_MODE=off`; patients get the browser's voice and nothing else changes.
- **Migrations and admin commands** need a path to Aurora from outside the API: see Open questions.

## Frontend and CloudFront

One CloudFront distribution serves the app and the API from the same domain, so the browser needs no CORS setup.

| Behavior | Origin | Settings |
| --- | --- | --- |
| Default (`*`) | S3 bucket with the Vite build (`frontend/dist`), private, via origin access control | Cached. A CloudFront Function rewrites paths without a file extension (e.g. `/welcome`, `/session/sit_to_stand`) to `/index.html` |
| `/api/*` | The API (choice below) | Caching disabled; forward the `Authorization` and `X-Id-Token` headers, query strings and the request body. `X-Id-Token` carries the ID token when a patient redeems an emailed invite |

**Don't use custom error responses** (403/404 → `index.html`) for page routing. They apply to the whole distribution, so they would also replace the API's real 401, 403 and 404 answers, and the sign-in screens depend on those.

**Choosing the `/api/*` origin.** Origin access control on a Lambda function URL is a poor fit here. CloudFront signs each request in the `Authorization` header, which our sign-in token also uses, and POST and PUT bodies must carry a SHA-256 hash in `x-amz-content-sha256` that the browser would have to compute ([AWS docs](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-lambda.html)). Two options that work:

1. **API Gateway HTTP API** in front of the Lambda, as the CloudFront origin. Passes `Authorization` through and allows 10 MB request bodies.
2. **Lambda function URL with auth type NONE**, and CloudFront adding a secret header the API checks. Built: set `ORIGIN_SECRET` on the Lambda and have CloudFront send the same value in an `X-Origin-Secret` origin header; requests without it get 403. Allows 6 MB request bodies.

Every endpoint already requires a valid Cognito token except `GET /api/health`, so either option is safe for dev.

**Frontend build settings** (`npm run build` in `frontend/`):

- `VITE_USE_MOCKS=false`
- `VITE_COGNITO_REGION=us-east-2`
- `VITE_COGNITO_CLIENT_ID=<app client id>`
- Leave out `VITE_DEV_TOKEN` and `API_PROXY_TARGET`: they are for local development only.

The browser calls `https://cognito-idp.us-east-2.amazonaws.com/` directly. If you add a Content-Security-Policy header, allow it in `connect-src`.

## Checking a dev deploy

A deploy works when every box below can be ticked, in this order.

- [ ] The budget alert from the decisions doc is fixed (`budget_emails` set, `foundation` re-applied) before anything new is created
- [ ] `alembic upgrade head` ran against Aurora and reports `0002`
- [ ] `GET /api/health` through the CloudFront domain returns `{"ok": true}`
- [ ] `GET /api/me` with no token returns 401 with `"code": "signed_out"`, not the app's HTML page
- [ ] Signing up in the app asks for no password, sends one 6-digit email code, and after it the app is signed in
- [ ] Signing in sends a 6-digit email code (from the SES sender), and typing it signs in
- [ ] With a code made by a clinician (or `DEMO2026` if the dev database was seeded), sign-up finishes and Today shows the plan
- [ ] `create-clinic` (migrate Lambda) emails the first head; signing up from that email's link shows the invitation, and accepting it opens the Patients list
- [ ] Reloading `/welcome` or `/help` in the browser shows the app, not an S3 error
- [ ] The Lambda's logs show no attempt to reach the internet (search for `jwks`)
- [ ] After the auto-pause delay you set with no requests, Aurora shows as paused, and the next request still succeeds

## Open questions

These need a decision between the cloud and backend tracks before or during the first deploy.

1. **Database password.** `DATABASE_URL` holds it. Simplest: Terraform reads it from Secrets Manager and sets the Lambda variable (encrypted at rest). Fetching the secret at runtime instead would need a Secrets Manager interface endpoint, which is billed hourly.
2. **Running migrations and admin commands.** Aurora is only reachable inside the VPC. Built: `backend.app.migrate.handler`, for a second Lambda from the same image (same `DATABASE_URL`, same VPC, invoked from the console or CLI only). Commands: `{"command": "upgrade"}` (default), `"current"`, `{"command": "create-clinic", "name": "...", "headFirstName": "...", "headEmail": "..."}`, `{"command": "invite-head", ...}`, `"list-clinics"`, and `"seed"` (only with `ALLOW_SEED=true`). `add-clinician` is gone (see Clinics and care teams). Still to decide: whether the deploy runs `upgrade` automatically.
3. **Which `/api/*` origin:** API Gateway HTTP API or a function URL with a secret header (see Frontend and CloudFront).
4. **Camera session uploads.** `POST /api/sessions` runs the pipeline inside the request and writes a debug file to a local folder next to the gold location, which fails on Lambda's read-only disk. Request bodies are also capped at 6 to 10 MB, and recordings can be larger. Build step 5 replaces this with uploads straight to S3 and Step Functions; until then, leave the endpoint unused in dev.
5. **Clinician MFA: decided.** No MFA and no passwords: everyone signs in with an email code (see Cognito). The authenticator-app steps and the `reset-mfa` admin command were removed.
6. **Unwell alerts.** Email only: the clinician, and the emergency contact if the patient agreed and saved their email (`NOTIFY_SMS=off`, so nothing goes through SNS). Needs `NOTIFY_MODE=aws`, a route from the VPC to SES, and SES production access so mail reaches contacts' unverified addresses.
7. **Patients' time zones** default to `America/Toronto`; nothing sets another zone yet.
8. **No backup for unacknowledged unwell reports.** Only the main clinician is emailed (see Clinics and care teams). If they never acknowledge, nobody else is told. A possible fix: email the clinic's heads after a set time. Not planned yet.
