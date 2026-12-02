

<p align="center">
  <img src="docs/assets/readme-banner.svg" alt="MoveMint — Refresh Your Mobility. Strength and mobility for older adults." width="100%">
</p>

[![critical path coverage](https://github.com/UofT-CSC490-F2026/MoveMint/raw/coverage-badges/critical.svg)](#test-coverage)
[![python coverage](https://github.com/UofT-CSC490-F2026/MoveMint/raw/coverage-badges/python.svg)](#test-coverage)
[![frontend coverage](https://github.com/UofT-CSC490-F2026/MoveMint/raw/coverage-badges/frontend.svg)](#test-coverage)
[![test coverage](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/coverage.yml/badge.svg)](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/coverage.yml)
[![tests](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/tests.yml/badge.svg?event=merge_group)](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/tests.yml)
[![terraform](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/terraform.yml/badge.svg?event=merge_group)](https://github.com/UofT-CSC490-F2026/MoveMint/actions/workflows/terraform.yml)
[![database](https://img.shields.io/badge/database-PostgreSQL%2017-336791)](backend/README.md)

**MoveMint helps older adults build strength and maintain mobility through camera-guided exercise at home.** When appointments are hard to access, handouts and videos leave people to judge their own form and count their own repetitions. MoveMint uses a laptop webcam to count repetitions, assess form, and give one spoken cue at a time, with simple controls and guidance usable from across a room.

Designed for older adults who can exercise independently, with a chair for support when needed, MoveMint also lets clinicians assign plans and review progress between appointments. Personal reference movements help account for individual differences in movement. Pose estimation runs in the browser, so **body landmarks, rather than webcam video, are sent to the server**.

Built for the University of Toronto's CSC490 course. The prototype supports sit-to-stand, shoulder abduction, and side leg raises; clinical evaluation remains future work.

<p align="center">
  <strong>Explore MoveMint</strong><br>
  <a href="https://d1kfi63lwtsztq.cloudfront.net">🌐 Live app</a> ·
  <a href="https://drive.google.com/drive/folders/1mQljOXDd_-HevOAleALCAOgzFiLoOa1C">🎥 Demo video</a> ·
  <a href="report/main.pdf">📄 Project report</a>
</p>

**Live app access:** The deployed app only works with approved email addresses to limit load and infrastructure costs. To explore MoveMint without an approved email, run the [local demo](#try-the-demo).

The deployed demo uses [synthetic app data](docs/synthetic-app-data.md) for people, plans, results, and camera sessions.

https://github.com/user-attachments/assets/29494db4-4c4b-4c66-ac15-ce242532ddf4

<p align="center">
  <strong>For Developers</strong><br>
  <a href="#try-the-demo">🧪 Try the demo</a> ·
  <a href="#run-the-full-app-locally">💻 Run locally</a> ·
  <a href="#test-coverage">✅ Test coverage</a> ·
  <a href="#reproduce-data-and-models">📊 Data &amp; models</a>
</p>

## Try the demo

Use **Node.js 22.12+ (22 LTS)** and npm. From the repository root, in PowerShell:

```powershell
npm --prefix frontend ci
$env:VITE_USE_MOCKS = "true"
npm --prefix frontend run dev
```

Open **http://localhost:5174**. Sign in as `margaret@example.com` for the patient view or `lee@example.com` for the clinician view; any six digits work as the mock email code. Mock mode needs no database, AWS account, or API key, and does not perform server-side form assessment. Open a new tab to reset its demo data.

Camera features need webcam permission and internet access to load MediaPipe's model and WebAssembly files. Use localhost for local camera access.

## Run the full app locally

Use **Python 3.12**, Node.js as above, and **Docker with Compose** running. PostgreSQL 17 runs in Docker; the API and frontend run on your machine. The commands below use PowerShell and start from the repository root. Bash instructions are in the [backend guide](backend/README.md#run-it-locally).

### 1. Start the database and API

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt

docker compose -f backend/docker-compose.yml up -d --wait
$env:DATABASE_URL = "postgresql+psycopg://movemint:movemint@localhost:5432/movemint"
$env:AUTH_MODE = "dev"
$env:NOTIFY_MODE = "log"
$env:SPEECH_MODE = "off"
$env:FORM_FEEDBACK_MODE = "heuristic"
$env:FORM_HEURISTIC_ONLY = "false"
$env:FORM_FAST_LIVE_ENABLED = "true"

.venv/Scripts/python.exe -m alembic -c backend/alembic.ini upgrade head
.venv/Scripts/python.exe -m backend.app.seed
.venv/Scripts/python.exe -m uvicorn backend.app.main:app --reload --port 8000
```

Leave this terminal running. The seed creates a fictional clinic, clinicians, and patients. `NOTIFY_MODE=log` logs notifications locally; speech uses the browser voice. Heuristic coaching uses local cues and the committed classifiers, so no OpenAI key or AWS credentials are required. Other settings are documented in [backend/.env.example](backend/.env.example).

### 2. Connect the frontend

In a second PowerShell terminal at the repository root:

```powershell
Invoke-RestMethod http://localhost:8000/api/health
$env:AUTH_MODE = "dev"
$env:VITE_USE_MOCKS = "false"
$env:VITE_DEV_TOKEN = .venv/Scripts/python.exe -m backend.app.dev_auth token dev-margaret
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open a new tab at **http://localhost:5174** and press **Sign in**. Vite proxies `/api` to port 8000; API documentation is at **http://localhost:8000/docs**. To switch to clinician Lee, stop Vite, regenerate `VITE_DEV_TOKEN` with `dev-clinician` instead of `dev-margaret`, restart Vite, and open a new tab. Tokens last 12 hours.

For the personalized classifier workflow, record and approve a baseline with at least three usable repetitions in the clinician view before assessing home repetitions. The seed's carried-over baselines unlock demo exercises but do not supply reference recordings. See the [frontend guide](frontend/README.md) for other demo accounts and the complete patient/clinician walkthrough.

### 3. Verify the setup

With PostgreSQL still running, from the repository root:

The pipeline suite also needs the root pipeline requirements and the pose model at `data/models/pose_landmarker_full.task`; see [Test coverage](#test-coverage) for dependency installation and the model download reference. Use pytest for all Python suites so both pytest-style tests and `unittest.TestCase` tests are collected, matching CI.

```powershell
npm --prefix frontend test
npm --prefix frontend run build
.venv/Scripts/python.exe -m pytest backend -q
.venv/Scripts/python.exe -m pytest data_pipeline/tests form-analysis-model/tests form-analysis-heuristic/tests -q
```

Backend tests create and reset a separate `movemint_test` database. Stop the app with Ctrl+C in each terminal, then `docker compose -f backend/docker-compose.yml stop`; the database volume persists. Seeding again adds missing records without resetting edits.

## Reproduce data and models

Raw datasets and generated tables under `data/` are **not included in Git**. The [data guide](data_pipeline/README.md#getting-the-data) lists sources and required layouts for UI-PRMD, KINECAL, REHAB24, and reviewed YouTube clips. Clinical joint recordings and video-derived poses are normalized into a shared pose schema, then measured into repetition-level features with participant-level train/test splits.

The following reproduces a **UI-PRMD sit-to-stand baseline**, independently of the report's later model variants. Download and extract UI-PRMD's segmented Kinect recordings, including correct and incorrect movements, to `data/sample-raw-data/UI-PRMD/Segmented/Kinect/{Positions,Angles}`. Use a fresh output location when repeating a run.

```powershell
# Separate pipeline environment: root requirements include video/AWS dependencies.
python -m venv .venv-pipeline
.venv-pipeline/Scripts/python.exe -m pip install -r requirements.txt
.venv-pipeline/Scripts/python.exe -m data_pipeline.clinical data/sample-raw-data/UI-PRMD/Segmented --segmented --output data/reproduction/silver --env-only
.venv-pipeline/Scripts/python.exe -m data_pipeline.gold data/reproduction/silver --output data/reproduction/gold --datasets ui_prmd --seed 490 --n-test 2 --env-only

# Separate training environment: its pinned PyArrow version differs from the pipeline.
python -m venv form-analysis-model/.venv
form-analysis-model/.venv/Scripts/python.exe -m pip install -r form-analysis-model/requirements.txt
$goldRun = (Get-Content data/reproduction/gold/LATEST).Trim()
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/train.py --gold-run "data/reproduction/gold/$goldRun" --features form --model logistic --train-sources ui_prmd --no-fit-assumed-normal --no-synthetic --seed 490 --output form-analysis-model/artifacts/reproduction-ui-prmd
```

Gold contains `rep_features.parquet`, `rep_baselines.parquet`, and `participant_splits.parquet`. Training writes `model.joblib`, reports, predictions, input hashes, and dependency versions. Preserve these files and the split assignments when comparing runs.

For the project's full experiments and deployed model recipes:

- [Model guide](form-analysis-model/README.md): movement features, synthetic faults, training, evaluation, and inference. Committed artifacts let the app run without retraining.
- [Report experiment notes](report/README-experiments.md): input run IDs, ablation settings, and figure generation. Some report results use committed artifacts because their source tables are not included; rerunning every figure's experiment requires those inputs.
- [AWS workflow guide](infra/WORKFLOW.md): version-pinned inputs and separate processing, verification, and publication stages. [Deployment instructions](infra/DEPLOYMENT.md) cover provisioning; local reproduction does not require AWS.

## Codebase map

| Path | Purpose |
| --- | --- |
| [frontend/](frontend/README.md) | React/Vite interface, browser MediaPipe, spoken guidance, and mock demo |
| [backend/](backend/README.md) | FastAPI, PostgreSQL/Alembic, authentication, plans, sessions, and alerts |
| [data_pipeline/](data_pipeline/README.md) | Source ingestion, pose normalization, calibration, and feature extraction |
| [form-analysis-model/](form-analysis-model/README.md) | Classifier training, saved models, and evaluation reports |
| [form-analysis-heuristic/](form-analysis-heuristic/README.md) | Geometric form checks and corrective cues |
| [exercises/](exercises/README.md) | Shared exercise definitions |
| [infra/](infra/README.md) | Terraform and reproducible AWS workflows |
| [report/](report/) | Final report, LaTeX sources, and experiment figures |

To rebuild the report with TeX Live and `latexmk`, run from the repository root:

```powershell
latexmk -cd -pdf -interaction=nonstopmode -halt-on-error report/main.tex
```

The generated PDF is `report/main.pdf`.

## Test coverage

The coverage badge shows the workflow status; percentage results appear in PR comments and the workflow's `coverage-reports` artifact.

Coverage reports measure the **critical path**: the code that runs when someone uses MoveMint (the web app, the
API and its migrations, and the session pipeline and form-analysis modules the API loads). Ops scripts,
workers, training and offline data pipelines are measured too and reported as "Tooling". The Python total
is the Python part of the critical path; the frontend total is all of `frontend/src`.
[`coverage.yml`](.github/workflows/coverage.yml) runs every suite on each PR and comments the table, then
again in the merge queue. A missed line floor (critical path 92%, Python 94%, frontend 89%) or a failed test
fails the coverage workflow. Coverage is not currently a required check in the [versioned main-branch ruleset](.github/rulesets/main.json), so a coverage failure alone does not block a merge under that configuration. Successful runs on main also publish percentage badges and a summary to the `coverage-badges` branch.
`backend/tests/test_critical_path.py` keeps the critical path complete: it fails if
the API loads a repo module the list leaves out.

Locally, use the app environment above with PostgreSQL running. Install the root pipeline requirements and `python-dotenv` as well to run the infrastructure and offline pipeline suites:

```powershell
.venv/Scripts/python.exe -m pip install -r requirements.txt python-dotenv==1.2.4 pytest-cov==7.1.0
New-Item -ItemType Directory -Force build/coverage | Out-Null
.venv/Scripts/python.exe -m pytest backend -q --cov --cov-report= --junitxml=build/coverage/pytest-backend.xml
.venv/Scripts/python.exe -m pytest infra/tests data_pipeline/tests -q --cov --cov-append --cov-report= --junitxml=build/coverage/pytest-pipelines.xml
.venv/Scripts/python.exe -m pytest form-analysis-model/tests form-analysis-heuristic/tests -q --cov --cov-append --cov-report=json --junitxml=build/coverage/pytest-models.xml
npm --prefix frontend run test:coverage -- --reporter=dot --reporter=json --outputFile=coverage/tests.json
.venv/Scripts/python.exe .github/scripts/summarize_coverage.py
```

The combined report is `build/coverage/summary/coverage-summary.md`. Pipeline tests need the pose model at `data/models/pose_landmarker_full.task`; the [coverage workflow](.github/workflows/coverage.yml) records its download URL and SHA-256 checksum.

## License

The MoveMint code is released under the [MIT License](LICENSE). The license
covers this repository's code only. Third-party datasets used for training and
evaluation (KINECAL, UI-PRMD, REHAB24) are not included in this license and
keep their own terms; download and use them under those terms.

