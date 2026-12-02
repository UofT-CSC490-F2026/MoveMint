# Synthetic app data

MoveMint has no real patients. The people, plans and results in the app's databases come from
the scripts below: names are made up, and emails end in `.example` (never delivered) except the prod
demo logins. No generator reads real recordings.

Real recordings do exist, and are kept out of git: the team's own camera sessions in a local
`data/frontend/landing` (used to tune the camera screens and to check the fall detector, see
[camera-exercise.md](frontend/camera-exercise.md)). The 1 December usability study also had real
participants using the app.

| Data | Generator | Where it goes | Used by |
|---|---|---|---|
| Demo clinic "Maple Street Physio (demo)": 3 clinicians, 3 patients, plans, 2 weeks of results, an invite and a referral code | [`backend/app/seed.py`](../backend/app/seed.py) (`python -m backend.app.seed`) | Local / dev Postgres | Local development (`AUTH_MODE=dev`) |
| Prod demo accounts and their history | [`infra/scripts/demo_users.py`](../infra/scripts/demo_users.py) `seed --file` with a copy of [`demo-users.example.json`](../infra/envs/prod/demo-users.example.json); app side in `backend/app/users_admin.py` | Prod Cognito + RDS | The live demo |
| One clinic per e2e test (head, 2 clinicians, 2 patients, emergency contact, codes) | [`frontend/e2e/db_helper.py`](../frontend/e2e/db_helper.py) `world` | `movemint_e2e` local database | Playwright e2e |
| Camera session payloads (`payload_version` 1) | [`data_pipeline/tests/frontend_fixtures.py`](../data_pipeline/tests/frontend_fixtures.py) `session_payload()` | Test temp dirs; `python -m data_pipeline.tests.frontend_fixtures out.json` for an example | Backend and pipeline tests |
| Faulty training reps | [`data_pipeline/synthetic.py`](../data_pipeline/synthetic.py) (+ `_arm`, `_leg`) | `GoldSyntheticRepFeatures` only | Model experiments, never app data ([2026-11-22 experiment](experiments/2026-11-22-synthetic-faults.md)) |

## How each is made

**Plans and results** (`seed.py`, `users_admin.py`). Plans reuse the frontend's mock plan
(`frontend/src/mocks/today.js`) or a short two-exercise plan. Results are tap-to-count
(`mode = manual`) at 10:00 Toronto time on chosen past days: reps start one below target and
drop by one every 4 days (never below 4), feeling alternates `easy` / `just_right`, and Ruth's
sit-to-stand is `hard` and stopped early every third day, so the clinician views have a trend and
an outlier to show. Deterministic: no random numbers, so screenshots and tests are repeatable.

**Accounts.** Seeded patients get made-up Cognito subs (`dev-…`, `demo-…`, `e2e-<tag>-…`), so
nobody can sign in as them, except prod demo accounts, which are real Cognito logins on
SES-verified team inboxes (`name+patient@…`). e2e worlds use a random tag per test, so tests never
share rows.

**Camera sessions** (`frontend_fixtures.py`). A stick figure built from the gold test pose
(`gold_fixtures.pose`) stands still for calibration, sits, then does `n_reps` sit-to-stand
cycles (1 s seated, 1.5 s rising, 0.6 s standing, 1.5 s sitting; trunk lean peaks at 30°
mid-way through each rise and sit) at `fps` frames a second. Knee bend follows a cosine ease between 0° and 90°. Each landmark gets
2 mm Gaussian noise (`seed`, default 0). Options add the failure cases the pipeline must handle:
`tilt_deg` (camera pitch), `sway` (moving during calibration), `duplicate_every` (repeated
frames), `multi_pose_every` (two people detected) and `camera_view`. Face, hand and foot
landmarks copy a nearby joint; visibility and presence are fixed at 0.95 / 0.99.

## Scope

Synthetic sessions are clean, regular movement: they test the contract, segmentation and
features, not model accuracy on real older adults. Model results come only from the labelled
datasets ([data guide](../data_pipeline/README.md#getting-the-data)). Browser rep counting is tested frame by frame in the frontend
suite; feeding a recorded video to e2e's fake webcam is a next step.
