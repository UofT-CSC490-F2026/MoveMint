# Backend refactor: plan

Status: 2026-12-01, checked against `main` (72a7394). One PR on `refactor-backend` (rebased onto `main`),
one commit per step. Kept in the repo so reviewers can follow what moved and why; the design decisions
themselves are in `backend/README.md` ("Backend structure: what we changed and what we kept").

## Goal

Make `backend/app` easier to read and review **without changing behaviour**: same endpoints, request
and response shapes, database schema, environment variables and deployment paths.

## Must not change

| Path | Used by |
|---|---|
| `backend.app.main:app` | both Dockerfiles (`uvicorn`), `infra/containers/api/smoke.py` |
| `python -m backend.app.migrate <command> '<json>'`, its command names and the JSON on its last line | deploy script (`upgrade`), systemd timers (`send-alerts`, `send-reminders`, `forget-invites`), `infra/scripts/demo_users.py` |
| `backend.app.coaching.load_analysis` | `smoke.py` |
| `python -m backend.app.admin`, `.seed`, `.dev_auth` | `backend/README.md`, frontend dev sign-in |
| Everything stays under `backend/app/` | the image copies `backend/__init__.py`, `alembic.ini`, `app/`, `migrations/` by fixed paths |
| Exercise names (`sit_to_stand`, `shoulder_abduction`, `side_leg_raise`) | must match `infra/worker/exercise_routes.py`, `form-analysis-model/exercise_models.json` and `EXERCISE_ALIASES`; nothing here renames them |

## Steps

### 1. `core/paths.py`

- [x] Add `backend/app/core/__init__.py` and `core/paths.py` with `BACKEND_DIR`, `REPO_ROOT`,
      `DEV_KEYS_DIR`, `ALEMBIC_INI`, `EXERCISES_DIR` (still overridden by the `EXERCISES_DIR` env var)
      and `FORM_ANALYSIS_MODEL_DIR`.
- [x] Use them in place of `Path(__file__).parents[n]` in `config.py:11`, `exercises.py:28`,
      `coaching.py:9` and `migrate.py:49`.
- [x] Test that each path exists.

### 2. Shared helpers out of the routers

Today 11 modules import from `patient_api` and 4 from `accounts`, mostly for these helpers.

- [x] Add `core/clock.py`: `utcnow`, `as_utc`, `day_bounds` (from `patient_api.py:52-69`) and `aware`
      (from `accounts.py:63`). `accounts.now()` is the same as `utcnow()`: replace it. `aware` stays
      separate from `as_utc` (it keeps the zone; `as_utc` converts).
- [x] Add `core/schemas.py`: `CamelModel` (from `patient_api.py:82`).
- [x] Update every import, and every `patient_api.utcnow()` / `accounts.now()` call, to `clock.utcnow()`
      (called through the module, so tests can patch it in one place).
- [x] Point the 19 `monkeypatch.setattr(patient_api, "utcnow", …)` in `backend/tests` at `clock` (imported
      as `app_clock`, since the tests already have a `clock` fixture).
- [x] `git grep` shows no code outside `backend/` imports the moved names, so no re-exports are needed.

### 3. Session endpoints out of `main.py`

- [x] Move the session and baseline-upload endpoints and their helpers (gzip, payload size,
      `save_session`) from `create_app()` into `sessions_api.py`, an `APIRouter` included by `main.py`.
      Paths stay the same.
- [x] Live-coaching state stays on `app.state` (one worker): read through `request.app.state`, no
      module-level copy.
- [x] `DemoJSONResponse` moves to `core/responses.py`, so `main.py` and `sessions_api.py` share it.
- [x] Point the 15 `monkeypatch.setattr(main, …)` patches at the new module (they patch names the
      session endpoints look up: `require_baseline`, `save_session`, `patient_for`, …, and `MAX_BODY_BYTES`).
- [x] `main.py` keeps `create_app()`, middleware (origin check), error handlers, router wiring, `app`
      and `handler`.

### 4. Backend docs

- [x] `backend/README.md`: add "Backend structure: what we changed and what we kept" (draft below).
- [x] `backend/README.md`: rewrite "Layout" (`core/`, `sessions_api.py`, `ratelimit.py`,
      `self_guided.py`; fix `migrate.py` and `admin.py` descriptions).
- [x] `backend/README.md`: mark "Running on Lambda" as not deployed (prod runs on EC2, `infra/DEPLOYMENT.md`),
      and say why in "Kept on purpose". Same in `migrate.py`'s docstring.
- [x] Update the endpoint list in `main.py`'s docstring.
- [x] `docs/backend-handover.md`: a note at the top pointing to `infra/DEPLOYMENT.md`.

### 5. Check

```bash
docker compose -f backend/docker-compose.yml up -d
pytest backend
pytest form-analysis-model/tests form-analysis-heuristic/tests
python -m infra.scripts.publish_api_image --skip-push   # builds the image and runs smoke.py
```

- [x] All pass: backend tests, form-analysis tests, image build and `smoke.py` (all three models load).
- [x] `git grep -nE "parents\[" backend/app` finds only `core/paths.py`.
- [x] `git grep -nE "from \.(patient_api|accounts) import .*\b(CamelModel|utcnow|as_utc|day_bounds|now|aware)\b" backend/app` is empty.
- [ ] No deploy while prod testing is under way; nothing in deployment changes, so it ships with the next release.
