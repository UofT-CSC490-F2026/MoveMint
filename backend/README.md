# MoveMint backend

FastAPI app for the patient and clinician web app. It runs locally with `uvicorn` and on AWS Lambda
through Mangum (`backend.app.main.handler`), so the code only has to be written once. Decisions and
build order are in the "MoveMint backend: proposed decisions" doc.

Done so far:
- Step 1: `GET /api/health` and `GET`/`POST /api/sessions`, ported from `a2/demo/server.py` with the
  same responses. Uploads go through the local pipeline (`a2/pipelines/frontend.py`).
- Step 2: Postgres tables and the first Alembic migration. Each processed upload is saved in the
  `sessions` table, so `GET /api/sessions` survives restarts. The other tables are ready for steps 3–4.

## Run it locally

From the repo root, with Python 3.11+ (the pipeline parses `...Z` timestamps):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt

docker compose -f backend/docker-compose.yml up -d     # Postgres on localhost:5432
cp backend/.env.example backend/.env                    # then: set -a; source backend/.env; set +a

alembic -c backend/alembic.ini upgrade head            # create / update the tables
python -m backend.app.seed                              # optional: patient "Margaret" + her plan

uvicorn backend.app.main:app --reload --port 8000
```

Then the frontend against it:

```bash
cd frontend
echo "VITE_USE_MOCKS=false" > .env.local
npm run dev                  # http://localhost:5174, proxies /api to http://127.0.0.1:8000
```

Uploaded sessions go to the `FRONTEND_*` locations in `a2/envs/.env.configs.local`
(`a2/data/frontend/`), or wherever `FRONTEND_LANDING_URI` / `FRONTEND_SILVER_URI` / `FRONTEND_GOLD_URI` point.

## Settings

| Variable | Default | Used for |
|---|---|---|
| `DATABASE_URL` | `postgresql+psycopg://movemint:movemint@localhost:5432/movemint` | App database (also used by Alembic and the seed) |
| `TEST_DATABASE_URL` | same server, database `movemint_test` | Tests only; created automatically |
| `FRONTEND_CONFIG` | `a2/envs/.env.configs.local` | `.env` file with the `FRONTEND_*` paths; `none` = environment only (Lambda) |
| `FRONTEND_*_URI` | from that file | Override landing / silver / gold locations (local paths or `s3://`) |

## Tables

| Table | What's in it |
|---|---|
| `users` | patients and clinicians; each patient gets a random `participant_id` (never their id or email) |
| `referral_codes` | codes a clinician creates and a patient redeems once (step 3) |
| `plan_items` | one exercise in a patient's plan: target reps *or* seconds, minutes, active dates |
| `exercise_results` | what `saveExerciseResult()` sends: sides, mode, feeling, optional camera `session_id` |
| `unwell_reports` | what `reportUnwell()` sends |
| `sessions` | index of camera uploads; `summary` is the exact `POST /api/sessions` response |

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
app/main.py       FastAPI app, routes, Mangum handler
app/db.py         engine, sessions, declarative base
app/models.py     the tables
app/seed.py       dev data (Margaret)
migrations/       Alembic migrations
app/sessions.py   land -> silver -> gold for an upload, and the summary it returns (from a2/demo/server.py)
app/config.py     settings from environment variables
tests/
```
