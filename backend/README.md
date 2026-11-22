# MoveMint backend

FastAPI app for the patient and clinician web app. It runs locally with `uvicorn` and on AWS Lambda
through Mangum (`backend.app.main.handler`), so the code only has to be written once. Decisions and
build order are in the "MoveMint backend: proposed decisions" doc.

Build step 1 (this): `GET /api/health` and `GET`/`POST /api/sessions`, ported from
`a2/demo/server.py` with the same responses. Sessions still go through the local pipeline
(`a2/pipelines/frontend.py`) and are listed from memory. Postgres is running but not used until step 2.

## Run it locally

From the repo root, with Python 3.11+ (the pipeline parses `...Z` timestamps):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt

docker compose -f backend/docker-compose.yml up -d     # Postgres on localhost:5432
cp backend/.env.example backend/.env                    # then: set -a; source backend/.env; set +a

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
| `DATABASE_URL` | `postgresql+psycopg://movemint:movemint@localhost:5432/movemint` | Postgres (from step 2) |
| `FRONTEND_CONFIG` | `a2/envs/.env.configs.local` | `.env` file with the `FRONTEND_*` paths; `none` = environment only (Lambda) |
| `FRONTEND_*_URI` | from that file | Override landing / silver / gold locations (local paths or `s3://`) |

## Tests

```bash
pytest backend
```

Tests run the real pipeline on synthetic sessions in a temporary folder, and call the Mangum
handler with an API Gateway event. They don't need Postgres yet.

## Layout

```
app/main.py       FastAPI app, routes, Mangum handler
app/sessions.py   land -> silver -> gold for an upload, and the summary it returns (from a2/demo/server.py)
app/config.py     settings from environment variables
tests/
```
