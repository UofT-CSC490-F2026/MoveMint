# Cloud pipeline plan: request for feedback

Branch: `a2-cloud-pipeline` (off `main` at `0746fa5`, after PR #8). Status: in progress, 2026-11-27.
Background: [data-platform-refactor.md](data-platform-refactor.md), the full proposal from 2026-11-25.
This page covers what we're doing first, why, and the questions we need answered.

## The problem

The cloud can't reproduce the model the app uses. The cloud training workflow runs the old
`a2.models.train` ladder, while the app loads `form-analysis-model`'s kinecal-v2. That model trains
on KINECAL, and KINECAL never reaches the cloud: the silver workflow accepts only UI-PRMD and
YouTube. The only place kinecal-v2 can be trained today is a laptop.

To ingest new exercises and train them in the cloud, the chain has to work end to end in the cloud first:

```text
PhysioNet / UI-PRMD / YouTube → silver (cloud) → gold (cloud) → form-analysis-model training (cloud)
```

> **Moving to the cloud is the first step because it causes the fewest merge conflicts right now.**
> Phase 1 changes almost only `a2/infra/`, which no other branch edits, plus two KINECAL files that
> `dev` doesn't touch. The parts of the refactor that move or rewrite shared pipeline code (the `a2/`
> move, the exercise registry, the gold schema) wait for Phase 2, after `dev` has merged into `main`.
> Doing those now would conflict with the backend and frontend work in progress on `dev`.

## Decisions so far

| Decision | Why |
|---|---|
| **Cloud first. Don't move `a2/` yet** | Moving `a2/pipelines` etc. to the top level would conflict with active work on `dev`: the backend there imports `a2.pipelines` in 8 places, and `dev` edits `a2/pipelines/frontend.py`, `shared/gold_schema.py` and `shared/rep_screen.py`. We tested the move: git carries teammates' edits across a pure move, but any new code that imports `a2.*` needs the import rewrite run again after merging. |
| **Branch off `main`** | `main` has the real trainer and kinecal-v2 (PR #8). `dev` doesn't yet. |
| **Keep the workflow's guarantees** | Version-pinned request manifests, a separate verify task, a write-once `SUCCESS.json`, one IAM role per stage. New datasets follow the same contract. |
| **Build on `exercises/*.json` from `dev`** | `dev` already defines `sit_to_stand`, `calf_raise` and `one_leg_stand` there. The pipeline's exercise registry should read the same definitions rather than make a second list. |

## Phase 1: move the work to the cloud (now, on this branch)

| # | Step | Touches | Conflict risk | Status |
|---|---|---|---|---|
| 1 | **KINECAL silver in the cloud**: new `kinecal` and `kinecal_fallers` datasets on the existing silver state machine | `a2/pipelines/kinecal.py`, `adapters/kinecal.py`, `a2/infra/worker`, `a2/infra/scripts/workflow.py`, `modules/workflow` IAM + tftest, both envs | low: no other branch edits these | done; ran in dev (`sts-001-kinecal*`) |
| 2 | Gold accepts KINECAL silver runs (one run per dataset, split roles carried forward) | `gold_worker.py`, `workflow.py` | low | done; ran in dev (`gold-sts-001`) |
| 3 | Cloud training runs `form-analysis-model`'s trainer (default: kinecal-v2 recipe), with `exercise_id` in the request; verify retrains and requires identical outputs. The ladder is retired from the cloud (nothing else uses it) | `training_worker.py`, `workflow.py`, Dockerfile | low | done; ran in dev (`train-sts-001`) |
| 3b | Training gate against a frozen baseline training run (A2 stage ⑤); failed gates are recorded as rejected | `training_worker.py`, `workflow.py` | low | code done; not yet deployed |
| 4 | One command: `run --name … --sources …` chains silver → gold → train; reruns resume | `a2/infra/scripts` | low | done; ran in dev |
| 4b | Terraform CI on pull requests touching `a2/infra` (fmt, validate, module tests; no AWS access) | `.github/workflows/terraform.yml` | low | code done |
| 4c | Chain in the cloud (EventBridge on `SUCCESS.json` or a parent state machine), so a run doesn't depend on the laptop staying awake and signed in | `modules/workflow` | low | |
| 5 | UI-PRMD copied once into `raw/datasets/ui_prmd/`; runs pin those objects instead of re-uploading | `a2/infra/scripts`, worker | low | partly done: `prepare --s3-prefix datasets/...` pins a batch already in S3 (`f112356`). Still to do: the one-time copy, and hashing in a task, because `prepare` currently streams every object through the laptop to compute SHA-256 |
| 6 | S3 prefixes by exercise (`silver/<exercise>/…`, `models/<exercise>/…`), a promotion step from accepted training runs to where the app loads models, and retiring `clinical_compute` (move the ECS cluster into `workflow` or `network`) | `modules/*`, workers | low | |
| 7 | YouTube download in the cloud (fetch task); spike first, because YouTube often blocks AWS IPs | new fetch stage | low | |

After steps 1–4 the current sit-to-stand model can be rebuilt entirely in the cloud. Steps 5–7 remove
the remaining laptop uploads. Housekeeping on the way: install `botocore` in the dev environment and fix
the macOS `/private` temp-path failure in `test_youtube_pose`.

## Phase 2: generalize the pipeline (after `dev` merges into `main`)

These change shared pipeline code that `dev` is editing, so they wait. Each is its own PR on the new layout.

| # | Step | Touches | Why it waits |
|---|---|---|---|
| 8 | **`a2/` move** (proposal Phase A): `a2/pipelines` → `pipelines/`, likewise `models/`, `infra/`, `demo/`, `schemas/`, `config/`, `data/`. Pure move in one commit, then one mechanical import rewrite (`a2.pipelines` → `pipelines`, …) that anyone can rerun after merging; a temporary `a2/pipelines` re-export shim; tag the pre-move commit `a2-final` | every Python import, Dockerfile, `.dockerignore`, path defaults, `AGENTS.md`, `a2/CLAUDE.md` | touches every file `dev` edits |
| 9 | **Exercise registry**: `ExerciseSpec` (rep or hold, aliases, required joints, feature schema, segmenter), seeded from `exercises/*.json`; sit-to-stand moves into `exercises/sit_to_stand/` with identical gold output | `pipelines/shared/*`, `gold.py` | `dev` edits `gold_schema.py`, `rep_screen.py` |
| 10 | **Source movement maps** (`datasets/sources.yaml`): UI-PRMD `m05`/`m07`…, KINECAL `STS-5`/`Tandem-Balance`…; the verifier glob and the KINECAL movement come from the map | adapters, verifier | depends on 9 |
| 11 | **Gold schema split** (G33–G35, needs team review): shared `GoldSegment` (rep or hold), per-exercise `GoldFeatures`, long-format `GoldBaseline`, plus a compatibility view so kinecal-v2 keeps working | `gold_schema.py`, `gold.py`, diagrams | `dev` edits `gold_schema.py` |
| 12 | **New exercises end to end**: tandem stance (hold, KINECAL), shoulder abduction (rep, UI-PRMD `m07`), calf raise (YouTube clips; start collecting now) | adapters, `exercises/`, training | depends on 9–11 |
| 13 | **Backend routes by `exercise_id`**, returning rep or hold results | `backend/` on `dev` | backend lives on `dev` |

Data collection for new exercises (YouTube clips, manifests) can start at any time: it adds files without
editing shared code.

### How step 1 works

KINECAL has about 37,000 single-frame text files per movement (90 people × ~410 frames), which is why
downloading it to a laptop is slow, and why a per-file request manifest would exceed the 2 MiB cap.

1. `prepare kinecal` (laptop): fetches only `register.csv` and lists PhysioNet's public bucket (about one
   listing call per participant, no frame downloads). It uploads two pinned files: the register and an
   **inventory** of every frame's key, size and MD5 ETag.
2. Process (Fargate): downloads the listed frames from PhysioNet over HTTPS, checks each one's size and
   MD5 against the inventory, and runs the existing KINECAL cleaner to write silver.
3. Verify (Fargate): re-lists PhysioNet to confirm the inventory is complete, downloads the frames again,
   maps them independently, and requires identical tables (the same rule UI-PRMD verification uses).

The tasks already allow outbound HTTPS (public IP, internet gateway, port 443), so no network changes
are needed. IAM changes: process may write the new `kinecal/` and `kinecal_fallers/` output folders, and
the silver process and verify roles may read `raw/datasets/*` (for `--s3-prefix` batches).

Before the first cloud run: publish a new workflow image, pin it in `workflow.auto.tfvars`, then
`terraform apply`. The image pinned today (2026-10-24) predates KINECAL support and would reject the request.

## Getting every source into the cloud without a laptop

Goal: no step that moves raw data runs on a laptop. A laptop (or later a scheduled job) only sends a
small request; Fargate fetches, checks and cleans.

| Source | Today | Plan |
|---|---|---|
| KINECAL | `kinecal download` mirrors ~37,000 files to the laptop | Step 1: the laptop lists PhysioNet only; Fargate fetches the frames |
| UI-PRMD | `prepare clinical` re-uploads the laptop's copy (in git, 702 MB) on every run | Copy it once into `raw/datasets/ui_prmd/`, or fetch it from the dataset's public download in a task. Later runs then pin those existing objects by version, with no re-upload. New movements (`m07` …) need only a request |
| YouTube | Every video must be cached under `a2/data/sample-raw-data/youtube` before `prepare youtube` uploads it | A fetch task runs `yt-dlp` on the reviewed manifest and writes videos and sidecars to `raw/` with checksums. The existing pose workflow then pins them. Spike first, because of AWS IP blocking |
| App sessions | Landed by the backend | Already cloud-side; no change |

The pinning contract stays the same in every case: a run's request names exact object versions and
checksums, so a rerun reads exactly the same bytes.

## Feedback we need

1. **Gold schema for holds (proposals G33–G35).** Balance holds have no reps; their result is time held
   plus sway. Proposal: a shared `GoldSegment` table (rep or hold), per-exercise feature tables, and a
   long-format baseline. Does this fit the backend's result types?
2. **Exercise registry.** Can the pipeline read `exercises/*.json` from `dev` as the source of truth for
   exercise IDs and aliases, or should the pipeline own the list?
3. **When to do the `a2/` move.** It needs `dev` merged into `main` first (or a short freeze). When suits
   the backend and frontend work?
4. **Raw data in git.** About 750 MB of raw data is tracked under `a2/data`. Should new raw data live
   only in S3 from now on?
5. **YouTube in the cloud.** If AWS IPs are blocked, is a laptop-side `fetch --target local` fallback acceptable?
6. **Reference reps chosen by label (`2ef07d4`).** Training now uses each person's first three *correct*
   reps as references, including held-out test people, as a stand-in for a supervised setup session.
   The app doesn't check its three reference reps, so the held-out numbers assume a setup step the app
   doesn't have yet. It also departs from the label-free baseline rule in `a2/CLAUDE.md`. Should the app
   add a checked setup session, or should training go back to label-free references?

Comment on the PR or the team chat. Nothing here is deployed: publishing the image and running
`terraform apply` happen separately, after review.
