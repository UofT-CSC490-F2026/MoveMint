# Cloud pipeline plan

Status 2026-11-28. PR 1 (`a2-cloud-pipeline`, draft) and PR 2 (`a2-cloud-pipeline-2`, stacked on it)
are deployed to dev. Background: [data-platform-refactor.md](data-platform-refactor.md), the full
proposal from 2026-11-25.

**Goal:** ingest new exercises and train them in the cloud, reproducibly, without a laptop moving data.

## How a run works now

```text
laptop: workflow run ──► raw bucket: silver requests + one pinned chain request
                                │
                     movemint-<env>-chain (parent state machine)
                                │
silver workflows (one per source, in parallel)
   → prepare task writes the gold request (pins the accepted silver runs)
   → gold workflow (features, train/test split carried forward)
   → prepare task writes the training request (pins gold + the baseline model)
   → training workflow (form-analysis-model trainer, then the gate)
each workflow: process → verify → record, accepted only once verified (write-once SUCCESS.json)
```

```sh
python -m a2.infra.scripts.workflow run --name sts-003 --sources kinecal_fallers \
  --silver-runs sts-001-kinecal clinical-20261024-infra youtube-20261024-infra \
  --previous-gold gold-sts-002 --baseline-run train-sts-002 --no-wait
```

- The laptop only prepares silver requests (KINECAL listing, UI-PRMD upload) and starts the chain.
  Steps 5 and 7 remove even that.
- A model whose held-out metrics are worse than the baseline's by more than 0.05 is recorded as
  `rejected`. A2's stage ⑤ gate is kept.
- Rerunning the same command resumes. Failures are emailed.

**Adding data to sit-to-stand:** run the chain with the new source; existing people keep their
train/test roles. **A new source dataset:** a silver adapter, its output folder in the workflow IAM,
and a verify step, then the same command. **A new exercise:** needs Phase 2 (registry, movement maps,
gold schema for holds); after that, `run --exercise <id> --sources …`.

## Decisions

| Decision | Why |
|---|---|
| Cloud first; move `a2/` later | Phase 1 touches almost only `a2/infra/`, so it doesn't conflict with other branches |
| Cloud training runs `form-analysis-model`, not the A2 ladder | The app uses kinecal-v2; nothing else used the ladder (checked across active branches) |
| Verify retrains and requires identical outputs | The trainer is deterministic; stronger than the ladder's spot checks |
| Gate against a frozen baseline training run | A2 stage ⑤; a failed gate still succeeds, recorded as rejected |
| Parent state machine, not EventBridge rules on `SUCCESS.json` | Choosing the next run's inputs needs state and compute that EventBridge lacks; one execution per chain with built-in retries and history |
| Keep the workflow guarantees | Version-pinned requests, a separate verify, write-once `SUCCESS.json`, one IAM role per stage |
| Exercise registry reads `exercises/*.json` | Already on `main` (from `dev`); one list of exercises for app and pipeline |
| About 6 mid-size PRs, one theme each | Easier to review and merge than one PR per step; the `a2/` move and risky spikes stay alone |
| YouTube is downloaded on a laptop, then seeded to S3 | YouTube blocks AWS IPs (spike); cookies or proxies would break its terms. Every run after the seed pins the S3 copy |

## Phase 1: the pipeline in the cloud

| PR | Steps | Status |
|---|---|---|
| **1** | 1 KINECAL silver in the cloud · 2 gold accepts KINECAL · 3 cloud training runs the app's trainer · 3b gate · 4 `run` command · 4b Terraform CI on PRs | ran in dev (`sts-001-*`, `gold-sts-001`, `train-sts-001`); draft PR open |
| **2** | 4c chain in the cloud (`modules/chain`, `modules/alerts`) · 5 UI-PRMD copied once into `raw/datasets/ui_prmd/`, hashed in a task | 4c tested in dev (`chain-sts-002`: every stage, gate registered, resume attached); 5 coded (`seed`, `run --s3-sources`, pinning from stored checksums), not yet deployed |
| **3** | 7 YouTube into S3: new clips use the existing laptop downloader (`python -m a2.pipelines.youtube --manifest …`), then `seed youtube`; videos already uploaded by an accepted run are copied inside S3 (`seed youtube --from-run`). Provenance lists each video's URL; runs pin the copy with `--s3-sources youtube=…` | spike: YouTube blocks AWS IPs. Coded; dev seeded (`datasets/youtube/v1` from `youtube-20261024-infra`); test chain `sts-004` running |
| **4** | 6 S3 and models by exercise (`silver/<exercise>/…`, `models/<exercise>/…`) · promote an accepted model to where the app loads it · retire `clinical_compute` (move the ECS cluster into `network` or `workflow`) | coded: `promote`, `clinical_compute` retired (cluster `moved` into `network`), alerts via `modules/alerts`; tests pass. `models/<exercise>/` in S3 deferred to the backend. Applied in dev (0 added, 8 changed, 6 destroyed; re-plan clean); `promote train-sts-004` tested |

### PR 4 design (proposed)

- **Promote a model:** a `promote` command copies an accepted, *registered* training run's outputs
  into `form-analysis-model/artifacts/<name>/` (the same files `train.py` writes) plus a
  `cloud-run.json` naming the run, its `SUCCESS.json` version and gate result. You commit it; the
  app keeps loading models from git, as today. Later, for a deployed backend, the same command can
  also write `models/<exercise>/current.json` in S3.
- **S3 layout by exercise, narrowed:** keep `runs/<run_id>/` as the immutable record (runs already
  carry `exercise_id`). Add only `models/<exercise>/` for promoted models. Moving silver and gold
  under exercise folders would churn every IAM path for little gain.
- **Retire `clinical_compute`:** its ECS cluster moves into `modules/network` with `moved` blocks
  (no recreate). The A2 single-task clinical deployment (task definition, roles, log group,
  `clinical_task` output) is removed; the silver workflow replaced it. Check A2's recovery
  evidence doesn't rely on it.
- **Alerts:** switch `modules/workflow` to `modules/alerts` with `moved` blocks, removing the copy.

Lessons from the dev runs, already fixed: verify needed a 60-minute limit; PhysioNet fetches needed
kept-alive connections (about 15× faster); the laptop chain broke on expired credentials, sleep and
network drops, which led to 4c.

## Phase 2: more than one exercise

`dev` has merged into `main`. The remaining blocker is active work in `form-analysis-model`
(`final-proj-form-analysis-model`): the `a2/` move needs it merged, or a short freeze.

| PR | Steps |
|---|---|
| **5** | 8 the `a2/` move: pure move in one commit, a rerunnable import rewrite, a temporary re-export shim, tag `a2-final` |
| **6** | 9 exercise registry (`ExerciseSpec` built on the app's existing `exercises/*.json`, adding pipeline fields only) · 10 source movement maps (`datasets/sources.yaml`: UI-PRMD `m05`/`m07`…, KINECAL `STS-5`/`Tandem-Balance`…) · 11 gold schema split for holds (G33–G35; split out if the team wants to approve it first) · 12 new exercises end to end: tandem stance (KINECAL), shoulder abduction (UI-PRMD `m07`), calf raise (YouTube) |
| backend | 13 backend routes by `exercise_id`, returning rep or hold results (backend team) |

Collecting data for new exercises (YouTube clips, manifests) can start any time; it adds files only.

## A2 limitations this plan covers

| A2 limitation | Where |
|---|---|
| Runs started by hand, no chaining | PR 1 `run`, PR 2 cloud chain |
| No CI | PR 1 (Terraform checks on PRs; the test CI runs separately) |
| Cloud registry separate from the app's model | PR 4 promotion step |
| `clinical_compute` predates module conventions | PR 4 |
| No app hosting, accounts or database | Backend team (`docs/backend-infra-decisions.md`) |

## Sources: getting every one into the cloud

| Source | Now | Plan |
|---|---|---|
| KINECAL | Laptop lists PhysioNet; Fargate fetches and checks ~29k frames per cohort | Done |
| UI-PRMD | `seed clinical` copies sit-to-stand (`m05`, 400 files, 24 MB) once from the git copy into `raw/datasets/ui_prmd/v1/`, with a provenance record (`v1.seed.json`: source, citation, git commit, checksums); runs pin it with `--s3-sources` | PR 2. Other movements (`m07`…) needed in Phase 2 are downloaded from the official source, not git, if UI-PRMD still fits those exercises |
| YouTube | Reviewed videos copied into `raw/datasets/youtube/v1/` from the accepted October run; new clips downloaded on a laptop, then seeded | PR 3. AWS IPs are blocked; cookies or proxies were ruled out (terms of service, account risk) |
| App sessions | Backend lands them in a local folder by default (`FRONTEND_LANDING_URI`) | Point it at S3 when the backend deploys; the frontend workflow already pins landed sessions |

## Feedback we need

Proposed answers (2026-11-28), partly from `final-proj-form-analysis-model`, which keeps developing in parallel.

1. **Holds schema (G33–G35): defer.** No camera-measured hold exists yet (`one_leg_stand` is tap-to-count).
2. **`a2/` move: after PRs 1–4 merge**, with a short sync or a follow-up PR into that branch.
   New layout: `infra/`, `data-pipeline/`, `data/`; `a2/` keeps `a2.pdf` and points to tag `a2-final`.
3. **Raw data: S3 only.** Remove the 702 MB UI-PRMD copy from git; keep small files code reads.
   YouTube can't be re-downloaded, so its S3 copy (versioned, backed up) is the one to protect.
4. ~~**YouTube.**~~ Decided: download on a laptop, seed once into S3.
5. **Reference reps by label: keep.** It stands in for the app's clinician-approved baseline session.
   To do: note this in `a2/CLAUDE.md`.
6. **Gate tolerance: keep ±0.05** (about 2 reps of slack); tighten as test sets grow.

Deploying: publish the image (`publish_image.py`), review `terraform plan`, then apply. Dev runs
these PRs; don't apply dev from `main` until they merge. See `a2/infra/DEPLOYMENT.md`.
