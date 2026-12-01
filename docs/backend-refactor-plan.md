# Backend refactor: plan and impact

Status: draft with proposed decisions, 2026-11-30, branch `refactor-backend`. Nothing has been moved
yet. Checked against `main` (1cea283), which now includes `demo-deployment` (#30) and the CloudFront
VPC origin (#35, #36), and against the frontend refactor (#40, `docs/frontend-refactor.md`). Section 12
lists what the two refactors share.

The goal is to restructure `backend/app` so it is easier to find things, review and test, **without
changing behaviour**: same endpoints, same request and response shapes, same database schema, same
environment variables, same deployment paths. Changes that do alter behaviour (section 6, marked
⚠) go in their own PRs afterwards.

---

## 1. What exists today

- `backend/app/` is flat: about 30 modules, ~13,000 lines of Python including tests.
- Routers, business logic and response shaping live in the same files. For example `accounts.py`
  holds `/me`, display settings, alert email, patient sign-up and referral codes.
- **Routers are used as libraries.** 15 modules import from `patient_api` (19
  `from .patient_api import …` lines), so moving routers before untangling these causes import loops.
- Router names are inconsistent: `patient_api`, `clinician_api`, `clinic_api`, `baseline_api` versus
  `accounts`, `invites`, `lifecycle`, `reminders`, `audit`, `birth_year`, `trends`, `speech`.
- `main.py` (430 lines) builds the app *and* defines the session upload endpoints and their
  helpers (gzip, payload size, `save_session`) inside `create_app()`.
- `models.py` is one 471-line file with every table.
- Scripts (`admin.py`, `migrate.py`, `seed.py`, `dev_auth.py`) sit next to the API code.
- **Four files work out paths from their own location** (`Path(__file__).parents[n]`). Moving them
  one folder deeper changes the result silently:

  | File | Path | If moved one level deeper |
  |---|---|---|
  | `config.py:11` | `DEV_KEYS_DIR = parents[1] / ".dev-keys"` | points at `backend/app/.dev-keys`: local dev sign-in breaks |
  | `exercises.py:26` | `REGISTRY_DIR = parents[2] / "exercises"` (unless `EXERCISES_DIR` is set) | points at `backend/exercises`: the deployed API fails at start-up (Docker doesn't set `EXERCISES_DIR`) |
  | `coaching.py:9` | `parents[2] / "form-analysis-model"`, added to `sys.path` | form analysis silently becomes "unavailable" |
  | `migrate.py:49` | `ALEMBIC_INI = parents[1] / "alembic.ini"` | safe, because `migrate.py` stays put |

- `data_pipeline` is imported in four modules (`config.py`, `main.py`, `live_inference.py`,
  `sessions.py`).
- **How it's deployed:** CloudFront sends `/api/*` through a VPC origin to one EC2 host's private
  IP (#35), running the API image (`infra/containers/api/Dockerfile`) with `uvicorn backend.app.main:app` and
  **one worker**, because live coaching keeps its context in memory. RDS Postgres, Cognito and SES
  sit behind it, and logs go to CloudWatch through Docker's `awslogs` driver. Each deploy runs
  `python -m backend.app.migrate upgrade` first, and systemd timers run `migrate send-alerts`
  (every 5 min), `send-reminders` (15 min) and `forget-invites` (daily). There is one environment
  (prod, the demo); there is no dev API. The Lambda setup in `docs/backend-handover.md` was never
  built: `main.handler` (Mangum) is still in the code but unused.
- About 35 test files in `backend/tests`, run against Postgres (`pytest backend`). The tests run in
  the merge queue or on "Run workflow", not on every push. The same workflow already runs the
  form-analysis tests that import the backend (`pytest form-analysis-model/tests
  form-analysis-heuristic/tests`), and a release check builds the API image and runs
  `infra/containers/api/smoke.py` inside it. No coverage measurement.

## 2. Target layout

```text
backend/app/
  main.py              create_app() + router wiring; `app` and `handler` stay here
  core/                config, db, auth, deps (ApiError, get_db, require_*), errors
    paths.py           BACKEND_DIR, REPO_ROOT, DEV_KEYS_DIR, REGISTRY_DIR: the only place paths are worked out
    permissions.py     every role and access check (section 6.4)
  models/              one file per area, all re-exported from models/__init__.py
    users.py  patients.py  clinics.py  sessions.py  plans.py  audit.py  ...
  schemas/             Pydantic request bodies (…In) and response schemas
  routers/             thin HTTP layer, one per area
    me.py  patients.py  clinicians.py  clinic.py  sessions.py  baselines.py
    invites.py  reminders.py  lifecycle.py  audit.py  speech.py  trends.py
  services/            business logic, no FastAPI imports
    access.py  baselines.py  sessions.py  live_inference.py  notify.py  users_admin.py
    reminders.py  lifecycle.py  invites.py  accounts.py  ...
    pipeline.py        the only module that imports data_pipeline
  migrate.py           stays: admin and scheduled commands (`python -m backend.app.migrate <command>`)
  coaching.py          stays: `load_analysis`, imported by the image's smoke test
  admin.py  seed.py  dev_auth.py
                       stay: CLI entry points (`python -m backend.app.…`)
```

Rules:

- A router parses input, checks the role, calls a service and returns a view. Services take a db
  session and plain values, so they can be tested without HTTP.
- Services never import routers or FastAPI. Routers never import other routers.
- Only `services/pipeline.py` imports `data_pipeline`, and it passes the pipeline only the
  pseudonymous `participant_id`, never user ids or names.

**Decision: deployment paths stay as they are.** Deployment, CI and the docs depend on them (see
section 5), and none of them may change in this refactor:

| Path | Used by |
|---|---|
| `backend.app.main:app` | `uvicorn` in `infra/containers/api/Dockerfile` (the deployed image) and `backend/Dockerfile`; `smoke.py`; local dev |
| `python -m backend.app.migrate <command> '<json>'`, with the command names, their fields and their JSON output | deploys (`upgrade`), systemd timers (`send-alerts`, `send-reminders`, `forget-invites`), `infra/scripts/demo_users.py` (`inventory`, `seed-users`, `remove-user`), admin steps in `infra/DEPLOYMENT.md` (`create-clinic`, `invite-head`, `list-clinics`, `seed`, `seed-demo`, `current`) |
| `backend.app.coaching.load_analysis` | `infra/containers/api/smoke.py`, run on every image build |
| `python -m backend.app.admin`, `.seed`, `.dev_auth` | `backend/README.md`, frontend dev sign-in |
| `backend.app.main.handler`, `backend.app.migrate.handler` | nothing deployed today (Lambda was never built); kept because `migrate`'s CLI calls `handler` and removing either is out of scope |
| `backend/requirements.txt`, `backend/requirements-dev.txt` | both Dockerfiles, CI |
| `backend/alembic.ini`, `backend/migrations/` | Alembic; the image `COPY` lines |
| `backend/__init__.py` and all app code under `backend/app/` | the deployed image copies only `backend/__init__.py`, `alembic.ini`, `app/` and `migrations/` |

How: `main.py`, `migrate.py`, `coaching.py`, `admin.py`, `seed.py` and `dev_auth.py` **stay at
`backend/app/`** as thin entry points. Their logic can move into `core/` or `services/`, but the
module and the public names (`app`, `handler`, `main()`, the CLI commands) stay where they are. All
new packages go under `backend/app/`, never next to it.

**Temporary shims.** While the moves happen, each moved module leaves a short re-export at its old
path. Tests and the form-analysis tests keep working unchanged until the last PR, which updates
every import and deletes the shims. Rules for shims:

- **List the names explicitly**, e.g. `from .services.sessions import SessionProcessor, land_payload`,
  not `import *`, which skips names starting with `_` and hides what still depends on the old path.
- **Never patch through a shim.** `monkeypatch.setattr(shim, "name", …)` changes the shim, not the
  code that runs. Patches target the new module (section 9).
- **Shims hold no state.** Module-level caches (e.g. the `@cache` function at `models.py:51`) live in
  exactly one module and are imported from there.

## 3. Step-by-step plan

### Overview

| Phase | PRs | What it does | Changes behaviour? |
|---|---|---|---|
| A. Agree | (none) | Decisions, owners, freeze dates | No |
| B. Prepare | 0–1 | Measure today; add tooling and safety tests | No |
| C. Move | 2–7 | Restructure into `core/`, `models/`, `services/`, `routers/` | No |
| D. Finish | 8–9 | Remove shims, write docs, format | No |
| E. Improve | 10–16 | Enums, providers, permissions, schemas, pagination, rate limits, client error reports | Some (⚠ marked) |
| F. Later | (none) | Transactions, strict typing everywhere, form-analysis packaging | Yes |

### Rules for every PR

- **Small and merged quickly.** Open each PR from an up-to-date `main` after the previous one has
  merged; don't stack PRs on each other.
- **Tests green, no behaviour change** (until phase E). Every check in section 8 that exists so far
  must pass.
- **Move, then edit.** Use `git mv` so history follows the file. Put the move in one commit and
  any edits in a separate commit after it. Keep moved files more than 50% unchanged so git detects
  the rename.
- **Review moves with** `git diff -M --color-moved=zebra` (or GitHub's moved-lines view), so pure
  moves look different from edits.
- **Leave a shim** at the old path of anything that moves, following the shim rules in section 2.
- **Fix patches in the same PR.** If a test patches a function that moved, point the patch at the
  new module (section 9).
- **Deployment paths never change** (section 2).

---

### Phase A. Agree (before any PR)

**Goal:** everyone knows what's happening and when.

- [x] **`origin/demo-deployment` is merged into `main`** (#30).
- [x] Re-check sections 1, 2, 4 and 5 against the merged `main` (paths, `migrate` commands, CI), and
      update this doc if anything moved. Done against 1cea283.
- [ ] **The frontend refactor (#40) merges before PR 2.** It edits `backend/README.md`,
      `patient_api.py` and `speech.py` (comments), `tests/test_exercises.py` (the counters path), and
      adds `tests/test_frontend_upload_contract.py`.
- [ ] Team agrees the proposed decisions in section 10.
- [ ] Assign an owner to each PR and set target dates (open question 8).
- [ ] Decide for each branch in open question 9 whether it lands before PR 2 or waits until after
      PR 8 (decision 7).
- [ ] Announce the freeze: no large backend changes while PRs 2–4 merge. Bug fixes are fine.
- [ ] Ask the `infra/` owner to review section 5 and to deploy after PR 2 and PR 8, outside demo
      times.
- [ ] Merge this doc, then delete the `refactor-backend` branch.

**Done when:** owners, dates and the freeze window are written in section 10.

---

### Phase B. Prepare

#### PR 0. Baseline (measurements only, nothing merged)

**Goal:** know exactly how the backend behaves today, so every later PR can be compared with it.

- [ ] Run `pytest backend` against local Postgres, with coverage.
- [ ] Run the three form-analysis tests that import the backend (section 4). Note whether they
      need extra dependencies or model files.
- [ ] Save `app.openapi()` and responses from the main endpoints (using seed data) to files
      outside the repo.
- [ ] Build the API image the way the release check does
      (`python -m infra.scripts.publish_api_image --skip-push`): note its size and that `smoke.py`
      passes.
- [ ] Run that image locally against local Postgres with seed data: time from `docker run` to a
      healthy `/api/health`, and response times for `/api/health` and `GET /api/patients`.
- [ ] Save the JSON output of every `python -m backend.app.migrate` command against seed data (the
      expected output for the contract test in PR 1).
- [ ] Record the import graph (`pydeps` or `import-linter`).
- [ ] Fill in the "Before" column of the baseline table at the end of this section.

**Done when:** the baseline table's "Before" column is filled in.

#### PR 1. Tooling and safety nets

**Goal:** add the checks that will catch mistakes in phases C and D, before moving any code.

Tooling:
- [ ] Root `pyproject.toml` with ruff for `backend/` only, rules including `B` and `BLE`. Don't
      reformat yet (that's PR 9).
- [ ] `.pre-commit-config.yaml` running ruff.
- [ ] `pip-tools` lockfile with hashes: `requirements.in` → `requirements.txt` (same file name, so
      Dockerfiles and CI don't change).
- [ ] `pytest-cov` in `requirements-dev.txt`.
- [ ] Add `pip` for `/backend` to `.github/dependabot.yml` (created by #40 for npm), grouped
      minor/patch like the frontend's, and `pip-audit` in CI to match its `npm audit --audit-level=high`.

Safety tests (section 7 and section 8):
- [ ] Every route except `/api/health` requires sign-in.
- [ ] Every table with a `patient_id`, `user_id` or `participant_id` column is covered by account
      deletion and data export.
- [ ] Contract test for every `migrate` command (section 2), called the way the host calls it
      (`main(["send-alerts"])`, `main(["create-clinic", '{"name": …}'])`): exit code, and the keys
      of the JSON it prints.

CI (`.github/workflows/tests.yml`, which runs in the merge queue and on "Run workflow"):
- [ ] Ruff and coverage. As in the frontend (9.12), a coverage floor on the safety-critical code:
      `notify.py` (`send-alerts`), `lifecycle.py` (delete and export) and `access.py`.
- [ ] Migrations, then `python -m backend.app.seed`, on the test database.
- [x] The three form-analysis tests: already run in `tests.yml`.

Release check (`.github/workflows/release-check.yml`, owner: `infra/`):
- [ ] It already builds the API image and runs `smoke.py`, which imports `backend.app.main` and
      `backend.app.coaching`. Add `import backend.app.migrate` and
      `python -m backend.app.migrate --help` to it, so a broken command line fails the build.

**Done when:** all new checks pass on `main`, and the release check builds the image from the
locked `requirements.txt`.

---

### Phase C. Move

#### PR 2. `core/`

**Goal:** a stable foundation that every other module imports.

- [ ] Move `config.py`, `db.py`, `deps.py` and `auth.py` into `core/`, with shims at the old paths.
- [ ] Add `core/paths.py` (`BACKEND_DIR`, `REPO_ROOT`, `DEV_KEYS_DIR`, `REGISTRY_DIR`) and replace
      every `Path(__file__).parents[n]` (`config.py`, `exercises.py`, `coaching.py`, `migrate.py`).
      Add a test that each path exists.
- [ ] Add `core/logging.py`: JSON logs (they reach CloudWatch through Docker's `awslogs` driver)
      plus a middleware that sets a request ID (CloudFront's `X-Amz-Cf-Id` header when present,
      otherwise a new UUID) and returns it in a response header.
- [ ] Update `backend/migrations/env.py` imports.
- [ ] Add mypy to CI: strict on `core/` (and on `services/` and `schemas/` as they appear),
      lenient elsewhere.

**Watch out:** set up logging and settings in `create_app()`, not in `lifespan`. Tests build the
app without running `lifespan`, so start-up code there would go untested.

**Done when:** path tests and mypy pass, dev sign-in works locally, the release check passes, and
the image runs on the demo host (section 8).

#### PR 3. Split `models.py` into `models/`

**Goal:** one file per area instead of one 471-line file.

- [ ] Split by area (`users.py`, `patients.py`, `clinics.py`, `sessions.py`, `plans.py`,
      `audit.py`, …).
- [ ] Re-export every model from `models/__init__.py`, so `from . import models` and Alembic's
      `env.py` still see every table.
- [ ] Keep the `@cache` function (now `models.py:51`) in exactly one module.

**Done when:** `test_migrations` passes and Alembic autogenerate shows no diff.

#### PR 4. Untangle shared logic

**Goal:** no module imports from a router, so routers can move without import loops.

- [ ] Move everything other modules import from `patient_api` (11 imports), and from any other
      router, into `services/`.
- [ ] Move the session endpoints out of `create_app()` into `routers/sessions.py`, and
      `save_session`, the upload helpers and `sessions.py` (`SessionProcessor`) into
      `services/sessions.py`. Update the string patches in `test_live_inference.py` in the same PR.
- [ ] Add `services/pipeline.py` as the only module that imports `data_pipeline`; it passes only
      `participant_id` to the pipeline.
- [ ] Narrow `except Exception` in `baselines.py:91` to the error it means, and log it.
- [ ] `tests/test_frontend_upload_contract.py` (from #40) passes unchanged: it checks the app's real
      upload against `validate_payload`, the contract `save_session` runs.

**Done when:** the import graph shows no module importing from a router, and OpenAPI is identical
to the baseline.

#### PRs 5–7. Routers and services, one area per PR

**Goal:** thin routers in `routers/`, business logic in `services/`.

| PR | Area | Modules today |
|---|---|---|
| 5 | Patients and me | `patient_api.py`, `accounts.py`, `birth_year.py` |
| 6 | Clinicians, clinic and baselines | `clinician_api.py`, `clinic_api.py`, `clinician_invites.py`, `baseline_api.py`, `baselines.py`, `access.py`, `trends.py` |
| 7 | Everything else | `invites.py`, `reminders.py`, `bulk_reminders.py`, `lifecycle.py`, `audit.py`, `speech.py`, `notify.py`, `live_inference.py`, `reference_capture.py`, `exercises.py`, `users_admin.py` (`coaching.py` stays where it is) |

In each PR:
- [ ] Move the router into `routers/` with a consistent name. Prefixes and paths don't change.
- [ ] Move business logic into `services/` (typed, no FastAPI imports).
- [ ] Move Pydantic request bodies into `schemas/` (optional).
- [ ] Update patches in tests to the new modules.
- [ ] PR 6 only: fix the N+1 query in `list_patients` with one grouped query.
- [ ] PR 7 only: slim `admin.py`, `migrate.py`, `seed.py` and `dev_auth.py` to entry points; they
      stay at `backend/app/`. Every `migrate` command keeps its name, fields and output (contract
      test).

**Done when:** OpenAPI and response snapshots are identical to the baseline, and
`test_access.py` passes without changes.

---

### Phase D. Finish

#### PR 8. Cleanup

**Goal:** no temporary code left, and docs match the new structure.

- [ ] Update every import to the new paths: backend tests and the three form-analysis tests.
- [ ] Delete all shims.
- [ ] Add to `backend/README.md`: a "Backend structure" section (layering rules and conventions,
      6.10) and a "where did X go" table (old module → new module).
- [ ] Split `backend/README.md` (663 lines) the way #40 split the frontend's (its 9.11): keep setup,
      tests and structure in the README; move the endpoint descriptions to `docs/backend/*.md`.
- [ ] Update the endpoint list in `main.py`'s docstring and the module names in `backend/README.md`
      and `exercises/README.md`.
- [ ] Optional: an `import-linter` rule in CI ("services don't import routers or FastAPI").
- [ ] Deploy to the demo host (outside demo times, after `python -m infra.scripts.deploy_api
      --check`), check the timers' next runs succeed, and fill in the "After" column of the baseline
      table.

**Done when:** the definition of done below is met, apart from formatting.

#### PR 9. Formatting

**Goal:** consistent formatting without cluttering earlier reviews.

- [ ] Run `ruff format` on `backend/`, as the only change in the PR.
- [ ] Add the commit hash to `.git-blame-ignore-revs` (the file #40 adds for its Prettier pass).
- [ ] Add `ruff format --check` to CI, as the frontend runs `npm run format:check`.

**Done when:** ruff passes in CI and `git blame` still shows the real authors.

---

### Phase E. Improve (one PR each; order matters)

| PR | Change | Section | Changes behaviour? | Done when |
|---|---|---|---|---|
| 10 | `StrEnum`s for roles and statuses; shared `core/time.py` | 6.3, 6.4 | No (stored values stay the same) | No bare role or status strings left |
| 11 | Typed dependency providers; tests use `dependency_overrides` instead of patching `main` and `patient_api`; settings checked in `create_app()`, refusing `NOTIFY_MODE=log` and `AUTH_MODE=dev` on AWS; API docs pages off outside dev | 6.6, 7 | Only for unsafe settings | No `monkeypatch.setattr(main, …)` left |
| 12 | `core/permissions.py`: one place for role and access checks | 6.4, 7 | ⚠ Could change access | `test_access.py` and the audit tests pass **unchanged**; focused security review |
| 13 | Response schemas, patient endpoints first; error codes as named constants | 6.2, 6.7 | ⚠ Can drop keys | Snapshots and `frontend/src/mocks/` match; still uses `DemoJSONResponse` |
| 14 | Pagination for `GET /api/sessions` and `GET /api/patients` | 11 (3.2) | ⚠ API change | Shape agreed with the frontend (open question 11); frontend updated in the same release |
| 15 | Rate limiting: an AWS WAF rate rule on CloudFront (owner: `infra/`), or an in-app limiter, which works because there is one uvicorn worker. Stricter on the referral-code endpoints | 11 (4.3) | ⚠ Requests over the limit are refused | Limits set, and tested locally before a release |
| 16 | Client error reports: one endpoint for the frontend's crash reports (its 9.7) and the CSP's reports (its 9.3) | 12 | ⚠ New route that may not need sign-in | Route sign-in test allowlists it on purpose; rate-limited (PR 15); logs ids and error names only (section 7.6) |

### Phase F. Later (not this term)

- Move commits into the service layer, one transaction per request (6.1). ⚠ The riskiest change.
- Strict mypy on all code.
- Response schemas for the remaining endpoints.
- Make `form_analysis` and `form_heuristics` installable, replacing the `sys.path` hack in
  `coaching.py` and `tests/test_abduction_coaching.py`. This changes both Dockerfiles and
  `.dockerignore`, so it's a deployment change with its own review.
- Stop backend tests importing `data_pipeline.tests.*` fixtures; share them through a small helper.

---

### Definition of done (phases B–D)

- [ ] PRs 0–9 merged.
- [ ] OpenAPI JSON and response snapshots identical to the baseline.
- [ ] Coverage not lower than the baseline.
- [ ] Container start and response times no worse than the baseline; the patient list faster
      after the N+1 fix.
- [ ] All CI checks in section 8 green, including the release check.
- [ ] The demo host runs the new image, and the scheduled commands still succeed.
- [ ] No module imports from a router; no shims left.
- [ ] Conventions and the "where did X go" table in `backend/README.md`.

### Baseline results (filled in at PR 0 and PR 8)

| Measure | Before (PR 0) | After (PR 8) |
|---|---|---|
| `pytest backend` | | |
| Form-analysis tests that import the backend | | |
| Coverage | | |
| Release check (image build + `smoke.py`) | | |
| Container start to healthy `/api/health` | | |
| `/api/health` response time | | |
| `GET /api/patients` response time (seed data) | | |
| API image size | | |
| Modules importing from a router | 11 imports from `patient_api` alone | 0 |

## 4. What is affected outside `backend/` (code and docs)

| Where | What references the backend | Impact | Action |
|---|---|---|---|
| `form-analysis-heuristic/tests/test_live_inference.py` | imports `backend.app.sessions.SessionProcessor`, `backend.app.live_inference.ContextExpired`, `backend.app.reference_capture.reference_check`; patches `"backend.app.live_inference.recording_rows"`, `"…calibrate"`, `"backend.app.sessions.land_payload"` | Imports keep working through the shims until PR 8. **String patches break silently** once the code moves: the name still exists at the old path but the code no longer looks it up there | Update the patch targets in the PR that moves the module; update the imports in PR 8 |
| `form-analysis-heuristic/tests/test_heuristics.py` | imports `backend.app.sessions.SessionProcessor` | Works through the shim | Update the import in PR 8 |
| `form-analysis-model/tests/test_production_feedback.py` | imports `backend.app.sessions.SessionProcessor` | Works through the shim | Update the import in PR 8 |
| `.github/workflows/tests.yml` | runs `pytest backend`, and the form-analysis tests in a separate job (merge queue and "Run workflow") | The three tests above already run in CI | None |
| `.github/workflows/release-check.yml`, `infra/containers/api/smoke.py` | builds the API image; `smoke.py` imports `backend.app.main.app` and `backend.app.coaching.load_analysis` | None: both stay | Add a `migrate` check in PR 1 |
| `infra/containers/api/host/movemint-api.sh`, `user_data.sh.tftpl` | `python -m backend.app.migrate upgrade` on deploy; timers run `send-alerts`, `send-reminders`, `forget-invites` | None while the commands keep their names and output | Contract test (PR 1) |
| `infra/scripts/demo_users.py` | runs `migrate inventory`, `seed-users`, `remove-user` over SSM and reads the last line of output as JSON | Breaks if the output changes or extra lines are printed after the JSON | Contract test (PR 1) |
| `infra/DEPLOYMENT.md` | `uvicorn backend.app.main:app`; `python -m backend.app.migrate create-clinic '…'` | None | None |
| `data_pipeline/` | does not import the backend. The backend imports it (`shared.*`, `adapters.frontend`, `frontend`, `session_summary`, `session_cache`, `gold`) and its test fixtures | None; PR 4 gathers these imports into `services/pipeline.py` | No change in `data_pipeline/` |
| `form-analysis-model/`, `form-analysis-heuristic/` | `coaching.py` finds them by path | Breaks if `coaching.py` moves without `core/paths.py` | Handled by PR 2 |
| `exercises/` | `exercises.py` finds the registry by path | **Deployed API fails at start-up** if the path is wrong | Handled by PR 2, with a test that the folder exists |
| `exercises/README.md` | names `backend/app/exercises.py`, `backend/tests/conftest.py`, migration `0020` | Docs only | Update paths in PR 8 |
| `frontend/` (after #40) | comments only: `vite.config.js`, `src/auth/providers.js`, `src/data/exercises.js`, `src/lib/pose/counters/index.js`. Real calls in `src/api/http.js`; mocks in `src/mocks/api.js` copy today's response shapes (`test/apiParity.test.js` keeps their exports equal). Error codes matched by string (section 12) | None for PRs 1–9. Response schemas (6.2) and error-code constants (6.7) must match | Check `http.js` and `mocks/api.js` when doing 6.2 and 6.7 |
| `frontend/test/__contract__/upload-*.json` | written by the frontend's `uploadContract.test.js`, read by `backend/tests/test_frontend_upload_contract.py` | Breaks if `validate_payload` or `save_session`'s contract moves without the test following | Keep the test passing unchanged (PR 4) |
| `backend/tests/test_exercises.py` | reads `frontend/src/lib/pose/counters` (moved by #40) | None after #40 | None |
| `docs/backend-handover.md` | describes a Lambda deployment that was never built | Already out of date | Optional: add a note at the top pointing to `infra/DEPLOYMENT.md` |
| `docs/email-only-alerts.md`, `docs/data-platform-refactor.md` | name `backend/app/*.py` files | Historical docs | Leave as is |
| `backend/README.md`, `admin.py` docstring | commands `python -m backend.app.admin/seed/dev_auth` | None: the commands stay | Update module names that move, in PR 8 |
| `infra/` workers and `infra/containers/workflow` | nothing: they don't import the backend | None | No change |

## 5. Deployment impact

The deployment (on `origin/demo-deployment`): CloudFront → one EC2 host running the API image with
one uvicorn worker → RDS Postgres. Nothing about it changes, because the paths in section 2 stay
fixed. This table is the checklist to confirm that before each deploy:

| Piece | Today | Impact | Check |
|---|---|---|---|
| API image (`infra/containers/api/Dockerfile`) | Python 3.12, arm64; copies `backend/__init__.py`, `alembic.ini`, `app/`, `migrations/`, plus `data_pipeline`, `exercises` and the form-analysis folders; `CMD uvicorn backend.app.main:app --workers 1 --proxy-headers` | None: `main:app` stays and new packages under `backend/app/` are copied automatically | Release check builds it and runs `smoke.py`; no new code outside `backend/app/` |
| `smoke.py` | imports `backend.app.main.app` and `backend.app.coaching.load_analysis` | None: both stay | Release check |
| Deploy script (`movemint-api.sh`) | runs `python -m backend.app.migrate upgrade`, then starts the container and polls `/api/health` with the origin secret | None while `upgrade` and `/api/health` behave the same | Contract test; health check after deploy |
| Scheduled jobs (systemd timers) | `docker exec movemint-api python -m backend.app.migrate send-alerts` (5 min), `send-reminders` (15 min), `forget-invites` (daily) | Alerts and reminders stop **silently** if a command breaks | Contract test; check the timers' runs in CloudWatch after each deploy |
| Admin commands (`demo_users.py`, `DEPLOYMENT.md`) | `migrate inventory`, `seed-users`, `remove-user`, `create-clinic`, `invite-head`, … over SSM; the last line of output is read as JSON | Breaks if output changes, or if logging prints after the JSON | Contract test |
| One uvicorn worker | live coaching keeps its context in memory (`app.state` processor) | None as long as that state stays in one place | Don't add module-level copies of it; live coaching test |
| Exercise registry | found by path from `exercises.py` | Fails at start-up if wrong | `core/paths.py` test; `smoke.py` |
| Alembic | `alembic.ini` `prepend_sys_path = %(here)s/..`; `migrations/env.py` imports `backend.app.models`, `.config`, `.db` | Breaks at PR 2 or 3 if `env.py` isn't updated. Migration files don't import app code | Autogenerate shows no diff |
| `.dockerignore` (repo root) | allowlists `backend/**`, `exercises/**`, form-analysis subfolders | None | None |
| Origin check | `create_app` refuses requests without CloudFront's `X-Origin-Secret` when `ORIGIN_SECRET` is set | Must keep running before every route, including `/api/health` | Keep the test; the deploy script's health poll fails if it breaks |
| `backend/Dockerfile` (local container) | Python 3.11, `uvicorn backend.app.main:app` | None | Optional: move to 3.12 to match the deployed image, in a separate commit |
| Environment variables (SSM parameters), Cognito, database schema | unchanged | None | None |
| Frontend API contract (`/api/*`, `{error, code}`) | unchanged | None | OpenAPI and response snapshots match |

**There is one environment, and it's the demo.** Deploy only outside demo and presentation times,
after `python -m infra.scripts.deploy_api --check`. Test each image locally first (PR 0 explains
how).

**Rollback:** no PR changes the database or the deployment paths, so rolling back is "redeploy the
previous image" (pinned in `api.auto.tfvars`), then revert the PR.

## 6. Code quality and best practices

The PRs in section 3 only move code. These changes make it more modular and readable. Each is a
separate PR after the moves. Items marked **⚠ changes behaviour** need the extra checks listed with
them. Numbers are from the code on 2026-11-30.

### 6.1 Layers with one job each

- **Routers do too much.** `patient_api.py` and `clinician_api.py` each run 13–15 queries directly,
  and route handlers commit (8 times in `accounts.py`, 6 in `patient_api.py`). Target:
  router (HTTP only) → service (rules) → data access.
- **One place commits. ⚠ changes behaviour:** it changes which writes succeed or roll back together.
  Either the service or a request-scoped unit of work in `get_db`, so a request that touches two
  services can't half-save. `audit.record(..., commit=False)` is a sign this is awkward today.
  Deferred until after this term (section 10).
- **Services don't import FastAPI.** `lifecycle.py`, `invites.py` and `accounts.py` reach into
  `request.app.state`. Pass in what they need (settings, sender, processor) through `Depends`
  providers instead.

### 6.2 Typed request and response contracts

- **No endpoint declares a `response_model`.** Responses are dicts built by `*_view()` helpers (22 in
  `clinician_api.py`, 20 in `patient_api.py`). Make them Pydantic response schemas. The OpenAPI docs
  become accurate, typos in keys are caught, and the frontend can generate types.
  **⚠ changes behaviour:** a `response_model` drops any key it doesn't declare. Compare with the
  response snapshots and the frontend mocks in `frontend/src/mocks/`. Start with the patient
  endpoints.
- **Keep the custom JSON encoder.** `create_app` sets `default_response_class=DemoJSONResponse`
  (`allow_nan=False`, `default=str`), which the session summaries rely on. Check that responses with
  a schema still go through it, especially NaN values and dates in session summaries.
- **Only 10 Pydantic request models.** Check for endpoints that read untyped bodies.
- **One naming convention for JSON.** Responses mix camelCase (`smsEnabled`) with snake_case inputs.
  Use one alias generator in a shared base schema instead of hand-written keys. **⚠ changes
  behaviour** if any key is renamed: the keys the frontend sees today must not change.

### 6.3 Name the magic strings

Roles and statuses are bare strings (`role == "head"` 7 times, `role == "patient"` 6,
`status != "active"` 5), and there are no `Enum`s. Add `StrEnum`s in one module (`Role`,
`PatientStatus`, `CodeStatus`, `AlertChannel`, …). The values stored in the database stay the same.

### 6.4 Remove duplication

- **Time:** `now()` and `aware()` are in `accounts.py`, `patient_api.py` has its own `now()`, and
  `migrate.py` calls `datetime.now(timezone.utc)` directly. Use one `core/time.py` or a `Clock`
  dependency, which also makes date-based tests simple.
- **Access checks:** `require_clinician`, `require_head`, `patient_for(..., need)` and inline
  `role ==` checks overlap. Put them in `core/permissions.py` with a small set of named checks.
  This is the most security-sensitive change in the plan: see section 7.
- **Code and invite status:** referral codes, patient invites and clinician invites repeat the same
  logic (`code_status`, `invite_status`, `forget_expired_*`). Share one helper.

### 6.5 Type hints and tooling

- **None of the ~320 functions has a return type hint.** New packages (`core/`, `services/`,
  `schemas/`) are fully typed and checked strictly by mypy in CI from PR 2; old code is typed as it
  moves.
- **No linter or formatter is configured** (no `pyproject.toml`, ruff or mypy). Add ruff (lint,
  import order, format) for `backend/` with per-directory settings in a root `pyproject.toml`, so it
  can be extended to the rest of the repo later, plus a pre-commit hook.
- **No lockfile.** Direct dependencies are pinned, sub-dependencies are not. Use `pip-tools` with
  hashes (section 11, item 1.3).
- Do the formatting pass as its own PR (PR 9), so reviewers can skip it.

### 6.6 Dependencies and configuration

- **Everything is stored on `app.state`:** settings, auth, sender, voice, processor and the
  sessionmaker. Wrap each in a typed provider (`get_settings`, `get_sender`, …). Tests can then use
  `app.dependency_overrides` instead of `monkeypatch.setattr(main, …)`, which removes the fragile
  patches described in section 9.
- **Validate settings once, at start-up**, so a missing or wrong environment variable fails
  immediately rather than on first use. This is also where unsafe settings are refused (section 7).
  **Do it in `create_app()`, not in FastAPI's `lifespan` hook:** tests build the app without
  running `lifespan`, and the (unused) Mangum handler turns it off, so start-up code there would
  go untested. The same goes for building the providers.

### 6.7 Errors and logging

- Keep `ApiError` and the `{error, code}` shape. Collect the codes (about 92 raises) into named
  constants or small factory functions, so there is one list the frontend can rely on. The frontend
  matches some codes by string (section 12), so add a contract test for them like the upload one.
- **Logging is uneven:** 9 modules use `logging`. `print` is fine for the CLI scripts (`admin`,
  `seed`, `dev_auth`). For the API, log JSON with a request ID, so CloudWatch Logs Insights can
  search it (logs arrive through Docker's `awslogs` driver). `migrate`'s commands must keep their
  JSON result as the **last line** of output, because `demo_users.py` reads it. What may be logged
  is in section 7.

### 6.8 Tests

- Add service-level unit tests that don't go through HTTP. Keep today's API tests as the contract
  tests.
- Move repeated setup (patients, clinics, sessions) into factories (`tests/factories.py`), using
  fictional people only (section 7).
- Remove the `sys.path` hack in `test_abduction_coaching.py` (optional follow-up in section 3).

### 6.9 Not in scope: async and the pipeline

- Almost all endpoints are sync, which suits sync SQLAlchemy. Don't switch to async in this
  refactor.
- `POST /api/sessions` runs the pose pipeline inside the request. Keep it behind the
  `SessionProcessor` interface and `services/pipeline.py`, so the planned move to S3 + Step
  Functions is a swap, not a rewrite.

### 6.10 Team conventions (written into `backend/README.md` in PR 8)

- The layering rules in section 2. Optionally enforce "services don't import routers or FastAPI"
  with a ruff rule or `import-linter`, so the structure doesn't drift back.
- Keep the module docstrings; they are good.
- Keep handlers short. `get_patient_detail` and `set_plan` in `clinician_api.py` mix queries, rules
  and response shaping.
- Use full names over abbreviations; public functions first, private `_helpers` after.

### 6.11 Order

These changes are scheduled as PRs 10–16 and phase F in section 3.

## 7. Privacy and security

MoveMint stores health data about older adults. The aim is a refactor that changes nothing about
privacy, **proven by tests rather than by careful review alone**.

1. **No route without sign-in.** A test walks `app.routes` and fails if any route except
   `/api/health` lacks a sign-in dependency (`get_current_user`, `get_claims`, `require_*`). Added in
   PR 1, before any router moves. The client error route (PR 16) is added to the test's exceptions by
   name.
2. **Access rules can't loosen by accident.** `test_access.py` must pass **without changes**
   through every refactor PR. A PR that needs to change it gets a focused security review. The same
   goes for the audit tests: the same actions must still be recorded. This matters most for
   `core/permissions.py` (6.4).
3. **Deleting an account and exporting data cover every table.** `delete_my_account` in
   `lifecycle.py` lists models by hand (`Alert`, `UnwellReport`, `Session`, `Patient`, `User`, …).
   A test checks that every table with a `patient_id`, `user_id` or `participant_id` column is
   handled by both delete and `export_my_data`, so a table can't be missed when `models.py` is split
   or a table is added later. Added in PR 1.
4. **Response schemas as an allowlist.** Once responses go through schemas (6.2), an accidental extra
   field can't leak. When writing them, decide field by field what each role sees (a clinician
   versus the patient), e.g. emergency contact details and `participant_id`.
5. **Unsafe settings refused at start-up.** `NOTIFY_MODE=log` writes email contents to the log, and
   `AUTH_MODE=dev` trusts a local key. The settings check (6.6) refuses to start on the demo host
   (whose settings come from SSM parameters) with either.
6. **Logging.** No names, emails, birth years or free text (such as unwell reports) in logs; only
   ids and error codes. `ApiError.extra` holds ids, never personal details (the existing rule).
7. **API docs pages off outside dev.** FastAPI serves `/docs` and `/openapi.json` by default
   (`main.py:209` doesn't turn them off). They aren't public today: CloudFront forwards only
   `/api/*` to the host (`infra/modules/app/web.tf`), and the host only accepts CloudFront. Turning
   them off (`docs_url=None, openapi_url=None` unless in dev mode) is cheap extra safety.
8. **Test data stays fictional.** Only seed-style people (Margaret, Lee) in factories and fixtures,
   and no recorded sessions from real people. `.env` and `.dev-keys/` stay out of git (they are
   untracked today).
9. **The pipeline sees only `participant_id`** (section 2), which keeps S3 and pipeline data
   pseudonymous when uploads move to S3.
10. **The repository is public, so CI logs are too.** Tests, the release check and new CI steps
    never print personal data, tokens or secrets, even fictional seed data beyond names already in
    the repo.
11. **Keep the origin check.** Moving middleware must keep the `X-Origin-Secret` check in front of
    every route (section 5).

## 8. Verification

| Check | Catches | Where |
|---|---|---|
| `pytest backend` with coverage, not lower than the baseline | broken behaviour; code the moves could break unnoticed | CI on every PR (merge queue; authors use "Run workflow" before asking for review) |
| The three form-analysis tests that import the backend | breakage outside `backend/` | Already in CI |
| `test_frontend_upload_contract.py` | the app's uploads no longer passing the pipeline's contract | Already in CI (from #40) |
| Release check: build the API image and run `smoke.py` (imports `main` and `coaching`, loads every model), plus `import backend.app.migrate` and `migrate --help` | wrong paths, imports that only fail in the image | Already exists; `migrate` check added in PR 1 |
| Run `python -m backend.app.admin`, `seed` and `dev_auth` with `--help` (if they support it) | broken CLI entry points | CI from PR 1 |
| Route sign-in test; delete and export coverage test; `test_access.py` unchanged | privacy regressions (section 7) | CI from PR 1 |
| OpenAPI JSON and response snapshots identical to the baseline | API changes | PRs 5–8, and every 6.2 PR |
| Alembic autogenerate shows no diff | tables lost when splitting models | PR 3 |
| Migrations then `python -m backend.app.seed` on the test database | a broken demo (the seed is what we present) | CI from PR 1 |
| Contract test for every `migrate` command, called through its command line: `upgrade`, `current`, `add-clinician` (disabled), `list-clinics`, `create-clinic`, `invite-head`, `seed`, `seed-demo`, `inventory`, `seed-users`, `remove-user`, `send-alerts`, `send-reminders`, `forget-invites`. Checks exit code and the keys of the JSON on the last line | silently stopping alerts and reminders; breaking deploys and `demo_users.py` | CI from PR 1 |
| Import graph (`pydeps` or `import-linter`) compared with PR 0 | routers still used as libraries; new import loops | After PR 4 and PR 8; optionally an `import-linter` rule in CI |
| Performance compared with PR 0 (table in section 3) | slower start-up from moved imports; the N+1 fix not working | After PR 8 |
| Local container run (the image against local Postgres): start-up, `/api/health`, sign-in with a dev token, one upload, one live-coaching session, `migrate upgrade` and `send-alerts` | anything only visible in the built image | Before each deploy |
| Demo-host deploy: health check passes, timers' next runs succeed in CloudWatch, sign-in and one upload | anything only visible on AWS | After PR 2 and after PR 8, with the `infra/` owner, outside demo times |

## 9. Risks and how to catch them

- **Tests that patch module attributes.** `backend/tests` patches functions through module objects
  (`monkeypatch.setattr(patient_api, …)` about 20 times, `setattr(main, …)` about 13 times), and the
  form-analysis tests patch by string. If a function moves, the patch no longer reaches the code.
  Tests may fail, or worse, still pass because they never ran the patched path. Update each patch to
  where the function is looked up, in the same PR that moves it, and review these tests closely.
  Long term, dependency providers (6.6) remove most of them.
- **Paths worked out from file location** (section 1). Handled by `core/paths.py` in PR 2 and the
  image import check.
- **Circular imports.** `deps`, `access` and `audit` are imported by almost everything, and routers
  are used as libraries. Moving `core/` first and untangling shared logic in PR 4, before any
  router moves, avoids loops.
- **Tables missing from Alembic** after splitting models. Caught by the re-exports in
  `models/__init__.py` plus an empty autogenerate diff.
- **Access loosened while merging permission checks.** Caught by the tests in section 7.
- **Breaking the scheduled and admin commands.** `python -m backend.app.migrate <command> '<json>'`
  is called by deploys, systemd timers and `demo_users.py`. A broken `send-alerts` or
  `send-reminders` fails **silently**: nobody is told a patient reported feeling unwell. Covered by
  the contract test in PR 1 and by checking the timers after each deploy.
- **Live coaching state.** With one uvicorn worker, live coaching keeps its context in memory on
  `app.state`. A refactor that creates a second copy (e.g. a module-level processor) would lose
  context between requests. Keep it in one place, and keep the live coaching tests.
- **Deploying over a demo.** There's only one environment. Deploy outside demo times, after
  `deploy_api --check`, and test the image locally first.
- **Different JSON output.** Response schemas could bypass `DemoJSONResponse` and change how NaN
  values and dates are written (6.2). Caught by the response snapshots.
- **Shims that hide problems.** `import *` skips private names, patches through a shim do nothing,
  and state in a shim is a second copy. Avoided by the shim rules in section 2.
- **Merge conflicts with teammates.** Announce the freeze, merge open backend PRs first, keep PRs
  small and merge them quickly. Planned feature work is handled by decision 7.
- **Teammates can't find code after the moves.** The "where did X go" table in PR 8.

## 10. Decisions

Proposed decisions are marked "Proposed" until the team agrees.

1. **PR strategy. Proposed:** a sequence of small PRs as in section 3, each opened from an
   up-to-date `main` (not stacked), with a short freeze on large backend changes during PRs 2–4.
2. **Moving the scripts into `scripts/`. Decided: no.** Deployment paths stay fixed (section 2).
3. **Form-analysis tests in CI. Done:** `tests.yml` already runs them in their own job. They are the
   only check that catches the `sessions`, `live_inference` and `reference_capture` moves.
4. **Form-analysis packaging and shared fixtures. Proposed: later,** as separate PRs after the
   refactor. Packaging changes both Dockerfiles and `.dockerignore`, which this refactor avoids.
5. **Deployment review. Proposed:** the owner of `infra/` (who built `demo-deployment`) confirms the
   checklist in section 5, adds the `migrate` check to the release check in PR 1, and deploys after
   PR 2 and after PR 8, outside demo times.
6. **Scope of section 6 this term. Proposed:**
   - Do: ruff and pre-commit, a lockfile, mypy in CI (strict on new packages), `core/paths.py`,
     structured logging, enums, the shared time helper, dependency providers,
     `core/permissions.py` (with the section 7 tests), response schemas for the patient endpoints,
     the N+1 fix.
   - Defer: moving commits into the service layer (⚠ the riskiest), strict mypy on old code,
     response schemas for the remaining endpoints, pagination (needs the frontend).
   - Ruff covers `backend/` only for now, configured in a root `pyproject.toml` so it can be
     extended. Formatting `data_pipeline/` and the form-analysis folders now would conflict with
     teammates' open work.

7. **Planned feature work. Proposed:** `origin/demo-deployment` **merges first**, before PR 0, since
   it is the deployment this plan protects. Other backend features in progress or planned (the
   branches in question 9, and "Backend routes by `exercise_id`, rep vs hold results" from
   `docs/data-platform-refactor.md`) either **merge before PR 2** or **start after PR 8**. Nothing
   merges in the middle of PRs 2–4. Bug fixes can land at any time and are rebased onto the moves by
   whoever owns the next refactor PR.

Still open:

8. Who owns each PR, and the target dates (including the freeze window)?
9. Which side of the refactor does each branch with unmerged backend changes land on (decision 7)?
   As of 2026-11-30 (commits touching `backend/` that aren't on `main`):

   | Branch | Commits | Last commit |
   |---|---|---|
   | `demo-deployment` | 5 | 2026-11-30 (merges first) |
   | `movemint-user-flow-changes` | 15 | 2026-11-28 |
   | `final-proj-more-exercises` | 7 | 2026-11-30 |
   | `final-proj-form-analysis-model` | 4 | 2026-11-28 |
   | `movemint-patient-screen-changes` | 3 | 2026-11-29 |
   | `more-exercise-data` | 2 | 2026-11-28 |
   | `movemint-extra-ui-ux-changes` | 2 | 2026-11-28 |

   Some may be abandoned; their owners should say which.
10. Which response fields each role should see (section 7, item 4): needs a decision per endpoint
    when the schemas are written.
11. Pagination for `GET /api/sessions` and `GET /api/patients` (section 11, item 3.2): agree the
    response shape with the frontend before building it.

## 11. Review against the backend checklist

The plan reviewed against a standard checklist for Python backends, checked against the code on
2026-11-30.

**Key:** ✅ covered by the plan · 🟡 partly covered · ❌ missing from the plan (now added) ·
➖ doesn't apply

### Summary

| Area | ✅ | 🟡 | ❌ | ➖ |
|---|---|---|---|---|
| 1. Structure and architecture | 1 | 1 | 1 | |
| 2. Code style and safety | 2 | 1 | | 1 |
| 3. Database and performance | 1 | 1 | 1 | |
| 4. Errors, security and testing | 1 | 3 | | |

Biggest gaps found: no lockfile, type checking left out of CI, an N+1 query and unpaginated lists,
no rate limiting, and one `except Exception` that hides errors.

### 1. Structure and architecture

| # | Checklist item | Today | Verdict | Action |
|---|---|---|---|---|
| 1.1 | Separate routers, services and repositories | Routers run queries and commit directly | 🟡 | The plan separates routers and services (§2, §6.1) but has no repository layer. **Decision (proposed):** queries stay in services for now; move a query into `repositories/` only when two services share it. At ~30 modules, a full repository layer adds more files than clarity |
| 1.2 | Configuration from the environment | `config.py` reads the environment into a frozen dataclass (`Settings`); `.env` for local use and untracked; no secrets in code | ✅ | §6.6 validates at start-up. Optional: switch `Settings` to `pydantic-settings`, which gives typed parsing and errors for free |
| 1.3 | Deterministic dependencies with a lockfile | `requirements.txt` pins direct dependencies with `==`, but sub-dependencies float and there's no lockfile or hashes | ❌ | **Added to PR 1:** `pip-tools` (`pip-compile --generate-hashes`) produces a locked `requirements.txt` from a short `requirements.in`. The file name the Dockerfiles and CI use stays the same, so deployment paths don't change. The API Dockerfile installs `boto3` separately with its own pin; moving it into the lockfile is the `infra/` owner's call. (`uv` would also work but changes the install commands) |

### 2. Code style and safety

| # | Checklist item | Today | Verdict | Action |
|---|---|---|---|---|
| 2.1 | Type hints everywhere, checked in CI | 0 of ~320 functions have return hints; no type checker | 🟡 | The plan deferred mypy. **Changed:** run mypy in CI from PR 2, strict on the new `core/`, `services/` and `schemas/` packages and lenient elsewhere. New code is typed from the start; old code is typed as it moves |
| 2.2 | Validate data at boundaries with Pydantic | 10 Pydantic request models; responses are raw dicts | ✅ | §6.2 (response schemas, patient endpoints first) |
| 2.3 | Ruff and pre-commit | Nothing configured | ✅ | §6.5, PR 1 and PR 9. **Added:** a `.pre-commit-config.yaml` running ruff, so problems are caught before a push |
| 2.4 | No mutable default arguments | None found (searched every `def`) | ➖ | Ruff rule `B006` (flake8-bugbear) keeps it that way: include `B` in the ruff rules |

### 3. Database and performance

| # | Checklist item | Today | Verdict | Action |
|---|---|---|---|---|
| 3.1 | Context managers for resources | `get_db` uses `with sessionmaker() as db`; file reads use `read_text` or `with`; AWS clients have timeouts | ✅ | Keep the pattern; services receive the session, never open their own |
| 3.2 | No N+1 queries; paginate lists; index common columns | 23 indexes defined. **N+1:** `list_patients` (`clinician_api.py:213`) runs one `UnwellReport` query per patient. **Unpaginated:** `GET /api/sessions` returns every visible summary; `GET /api/patients` returns every patient. Audit and detail lists already use `limit` | 🟡 | **Added:** fix the N+1 with one grouped query (`max(reported_at)` by patient) when `list_patients` moves to a service (PR 6). Pagination ⚠ changes the API: a separate PR agreed with the frontend (§10, question 11). Check indexes against the new queries |
| 3.3 | Async for I/O, background workers for heavy work | All endpoints are sync, which matches sync SQLAlchemy. The pose pipeline runs inside `POST /api/sessions` | ❌ | Kept sync on purpose (§6.9): switching to async would need async SQLAlchemy and psycopg, a big change. With one uvicorn worker, sync endpoints already run in FastAPI's thread pool, so requests don't block each other. Scheduled work already runs outside requests (systemd timers). **Added:** the pose pipeline should leave the request path later, through the planned S3 + Step Functions route (or a worker on the host), which fills the "background worker" role. `services/pipeline.py` makes that a swap |

### 4. Errors, security and testing

| # | Checklist item | Today | Verdict | Action |
|---|---|---|---|---|
| 4.1 | Catch specific exceptions | 8 `except Exception` blocks. 7 are deliberate fallbacks at the edge of the system (AWS calls, Polly, live coaching, recording deletion) and log or record the error. **One hides errors:** `baselines.py:91` returns 0 usable reps on any error, with no log | 🟡 | **Added:** narrow `baselines.py:91` to the missing-file error it means (e.g. `FileNotFoundError`) and log it. Keep the others, each with a comment saying why it is broad. Ruff rule `BLE001` flags new ones |
| 4.2 | Structured JSON logs with request IDs | `logging` in 9 modules; plain text; no request ID | 🟡 | §6.7. **Added:** one logging setup in `core/logging.py` (`structlog`, or the standard library with a JSON formatter) and a middleware that sets a request ID and returns it in a response header. Use CloudFront's `X-Amz-Cf-Id` when present |
| 4.3 | Protect against common web vulnerabilities | **SQL injection:** all queries use the SQLAlchemy ORM; `text()` appears only in fixed index conditions. **Passwords:** none stored; Cognito handles sign-in with emailed codes, so hashing doesn't apply. **Rate limiting:** none in the app or the plan | 🟡 | **Added:** there's no API Gateway, so either an AWS WAF rate rule on CloudFront (owner: `infra/`; adds a small monthly cost) or an in-app limiter, which works because there's one uvicorn worker. Tighter limits on `POST /api/patients` and `POST /api/me/referral-code`, where codes are guessed. Codes are 8 characters from 31 (~850 billion combinations) and need a verified email, so the risk is low, but a limit is cheap. Section 7 covers the rest (sign-in on every route, access tests, unsafe settings) |
| 4.4 | Unit tests for logic, integration tests against a real database | API tests run against real Postgres in CI (good). No unit tests for business logic | ✅ | §6.8: service-level unit tests as logic moves into `services/`; keep the API tests as integration tests |

### Changes made to the plan from this review

- **PR 1** also adds: `pip-tools` lockfile with hashes, `.pre-commit-config.yaml`, ruff rules
  `B` and `BLE`.
- **PR 2** also adds: mypy in CI (strict on new packages), `core/logging.py` with request IDs.
- **PR 4** narrows `except Exception` in `baselines.py:91`.
- **PR 6** fixes the N+1 query in `list_patients`.
- **New, separate PRs:** pagination (needs frontend agreement); rate limiting in `infra/`.
- **Decision 6** updated: mypy is in scope this term.

## 12. Consistency with the frontend refactor (#40)

Checked against `refactor-frontend` (6c579e8) and `docs/frontend-refactor.md`.

### Same conventions on both sides

| Topic | Frontend (#40) | Backend (this plan) |
|---|---|---|
| Lint, format, types in CI | ESLint, `prettier --check`, `checkJs` opted in per file | ruff (PR 1), `ruff format --check` (PR 9), mypy strict on new packages (PR 2) |
| Formatting commit | its own commit, in `.git-blame-ignore-revs` | PR 9, same file |
| Coverage | a floor on fall detection, `contactChannel` and the counters | a floor on `notify`, `lifecycle`, `access` (PR 1) |
| Dependency updates | Dependabot (npm), `npm audit --audit-level=high` | Dependabot (pip), `pip-audit` (PR 1) |
| Settings | read once in `src/config.js` | checked once in `create_app()` (PR 11) |
| Personal data | `lib/storage.js` lists what stays on the device; sign-out clears it | delete and export cover every table (PR 1) |
| Contract tests | upload contract (`test/__contract__`) | keep it passing (PR 4); add an error-code contract (PR 13) |
| Docs | behaviour moved to `docs/frontend/*.md` | behaviour moved to `docs/backend/*.md` (PR 8) |

### What the backend must keep for the frontend

- **Error codes the frontend matches by string.** They keep their names through PR 13; its contract
  test covers this list: `expired` (any 401 with it shows "signed out to keep your information
  safe"), `not_registered`, `no_clinic`, `already_registered`, `invalid_code`, `code_used`,
  `code_expired`, `sign_in_to_finish`, `invite_wrong_email`, `birth_year_needed`,
  `invalid_birth_year`, `invalid_email`, `contact_email_needed`, `sms_disabled`, `speech_off`,
  `needs_baseline`, `coaching_context_expired`. Find them with
  `git grep -nE 'code === "' -- frontend/src`.
- **401 means signed out.** The frontend signs out on any 401, so PRs 11 and 12 (providers,
  permissions) must not turn a 403 into a 401 or the reverse; `test_access.py` unchanged covers it.
- **Pagination (PR 14)** changes `src/api/http.js` and `src/mocks/api.js` in the same release;
  `test/apiParity.test.js` keeps their exports equal.

### What the frontend needs from the backend

- **Client error reports (PR 16).** #40's error boundary logs a `movemint.crash` line with nowhere
  to send it (its 9.7), and its CSP is report-only with no `report-uri`, so reports only reach the
  tester's console. One endpoint can take both. Browsers send CSP reports without a token, so the
  route sign-in test (PR 1) allowlists it by name.

### Process

- #40 landed as one PR (16 commits, 269 files), although its plan asked for the file moves in a
  separate PR. **Proposed:** the backend keeps the small PRs in section 3, because there is one
  deployed environment and the moves depend on shims and patch updates reviewed area by area.
