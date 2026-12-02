# MoveMint

[![critical path coverage](https://github.com/UofT-CSC490-F2026/MoveMint/raw/coverage-badges/critical.svg)](#test-coverage)
[![python coverage](https://github.com/UofT-CSC490-F2026/MoveMint/raw/coverage-badges/python.svg)](#test-coverage)
[![frontend coverage](https://github.com/UofT-CSC490-F2026/MoveMint/raw/coverage-badges/frontend.svg)](#test-coverage)
[![tests](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/tests.yml/badge.svg?event=merge_group)](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/tests.yml)
[![terraform](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/terraform.yml/badge.svg?event=merge_group)](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/terraform.yml)
[![database](https://img.shields.io/badge/database-PostgreSQL%2017-336791)](backend/README.md)

Train and evaluate sit-to-stand correctness classifiers with
[form-analysis-model](form-analysis-model/README.md). The guide also explains the
additional labels needed for specific natural-language correction feedback.

The web app: [frontend](frontend/README.md) (React), [backend](backend/README.md) (FastAPI, PostgreSQL)
and [infra](infra/README.md). The prod demo serves both from one CloudFront URL, with the API on one EC2
host, RDS, Cognito email sign-in and SES email; release, redeploy and teardown are in
[infra/DEPLOYMENT.md](infra/DEPLOYMENT.md#5-the-demo-web-app-prod-only). All app data (people,
plans, results, camera sessions) is synthetic: [docs/synthetic-app-data.md](docs/synthetic-app-data.md).

## Test coverage

The badges measure the **critical path**: the code that runs when someone uses MoveMint (the web app, the
API and its migrations, and the session pipeline and form-analysis modules the API loads). Ops scripts,
workers, training and offline data pipelines are measured too and reported as "Tooling". The python badge
is the Python part of the critical path; the frontend badge is all of `frontend/src`.
[`coverage.yml`](.github/workflows/coverage.yml) runs every suite on each PR and comments the table, then
again in the merge queue, where a line floor (critical path 92%, python 94%, frontend 89%) or a failed test
stops the merge. On main it refreshes the badges (kept on the `coverage-badges` branch, since main only takes
merge-queue changes). `backend/tests/test_critical_path.py` keeps the critical path complete: it fails if
the API loads a repo module the list leaves out.

Locally, from the repo root (the backend needs Postgres: `docker compose -f backend/docker-compose.yml up -d db`):

```bash
pip install pytest-cov==7.1.0
python -m pytest backend -q --cov --cov-report= --junitxml=build/coverage/pytest-backend.xml
python -m pytest infra/tests data_pipeline/tests -q --cov --cov-append --cov-report= --junitxml=build/coverage/pytest-pipelines.xml
python -m pytest form-analysis-model/tests form-analysis-heuristic/tests -q --cov --cov-append --cov-report=json --junitxml=build/coverage/pytest-models.xml
npm run test:coverage --prefix frontend -- --reporter=dot --reporter=json --outputFile=coverage/tests.json
python .github/scripts/summarize_coverage.py   # build/coverage/summary/coverage-summary.md
```
