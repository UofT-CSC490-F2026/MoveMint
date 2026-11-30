# Cloud pipeline plan

**Retired 2026-11-29.** The team chose Option A: sit-to-stand keeps `gold.py`, every other
exercise uses the separate `exercise_gold.py` (`exercise_v5`), so PR 6 (one gold contract) and
PR 7 below won't be built. New exercises are owned by teammates; how to run them in the cloud is
in [infra/WORKFLOW.md](../infra/WORKFLOW.md). Kept as a record for the write-up.

Status 2026-11-28. Phase 1 (PRs 1–4, #12–#16) is merged into `main`. Dev runs
`a2-cloud-pipeline-4-exercise-ingestion` (PR 5a), rebased on `main`.

**Goal:** ingest new exercises and train them in the cloud, reproducibly, without a laptop moving data.

Why each choice was made: [cloud-pipeline-decisions.md](cloud-pipeline-decisions.md). Background:
[data-platform-refactor.md](data-platform-refactor.md), the full proposal from 2026-11-25.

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
python -m infra.scripts.workflow run --name sts-003 --sources kinecal_fallers \
  --silver-runs sts-001-kinecal clinical-20261024-infra youtube-20261024-infra \
  --previous-gold gold-sts-002 --baseline-run train-sts-002 --no-wait
```

Rerunning the same command resumes. Failures are emailed. A model worse than the baseline's held-out
metrics by more than 0.05 is recorded as `rejected`.

## Phase 1: the pipeline in the cloud (done)

| PR | Delivered |
|---|---|
| 1 (#12) | KINECAL silver in the cloud; gold accepts KINECAL; cloud training runs the app's trainer; gate; `run`; Terraform CI on PRs |
| 2 | Cloud chain (`modules/chain`, `modules/alerts`); UI-PRMD `m05` seeded once to `raw/datasets/ui_prmd/v1/`; `run --s3-sources` |
| 3 | YouTube: downloaded on a laptop, then `seed youtube` (`--from-run` copies inside S3) |
| 4 (#16) | `workflow promote` into `form-analysis-model/artifacts/<name>/`; `clinical_compute` retired; alerts via `modules/alerts`; old task definitions kept (`skip_destroy`) |

Tested in dev: chains `chain-sts-002` and `chain-sts-004` ran every stage; `promote train-sts-004`.

## Phase 2: more than one exercise

Exercises are ingested in parallel. Collecting data (clips, manifests, datasets) can start any time.

### PR 5a: exercise ingestion (`a2-cloud-pipeline-4-exercise-ingestion`)

Ran in dev (`exercise-gold-mobility-20261128-v1`): KINECAL balance trials and UI-PRMD `m06`.

1. Open the PR into `main`; the team reviews it.
2. Keep its balance data in S3 as measurements; nothing trains on it.
3. Its separate exercise gold (`exercise_gold_schema.dbml`) is replaced by the one contract in PR 6.

### PR 5: the `a2/` move (after 5a merges, one-hour freeze)

Layout: `a2/infra/` → `infra/`; `a2/pipelines/`, `envs/`, `diagrams/`, `demo/` → `data_pipeline/`;
`a2/data/` → `data/`. `a2/` keeps `a2.pdf` and a README pointing to tag `a2-final`. No shim.
`a2/models/`: the A2 ladder stays only in the tag; `augment.py` → `data_pipeline/synthetic.py`
(with `test_augment.py`).

1. Finish running chains (the image isn't pinned per request, so a resumed chain would run the new code).
2. Tag `a2-final` on `origin/a2` (669988c).
3. One commit with only `git mv`, then one with a rerunnable import and path rewrite.
4. Rewrite every `a2.` import and `a2/` path: backend, `form-analysis-model` (`form_analysis/paths.py`),
   `form-analysis-heuristic` tests, frontend comments, `.dockerignore`, the Dockerfile `COPY`s and
   `ENTRYPOINT`, `modules/chain` `entryPoint`, `.github/workflows/terraform.yml`, `IAM.md`, and docs
   citing the ladder (link them to the tag).
5. Fix `PROJECT_ROOT` (`shared/config.py`, `parents[3]` depends on folder depth), with a test.
6. Make the private helpers the backend imports public (`gold._join`, `frontend._recording_rows`).
7. Download the pose model in the Dockerfile from `MODEL_URL` with a pinned SHA-256; laptops cache
   it under `data/` (gitignored).
8. Move `a2/CLAUDE.md` content that is still true into `data_pipeline/README.md`, including that
   reference reps are chosen by label; delete `a2/CLAUDE.md`.
9. Move the gitignored local files by hand (`*.local.auto.tfvars`, `.terraform/`). State doesn't move
   (the key is explicit in `backend.hcl`).
10. Publish the image, apply dev, run one smoke chain.

### PR 5b: follow-up into `final-proj-form-analysis-model` (right after PR 5)

1. Merge `main` (it is 27 commits behind) and run the same import and path rewrite.
2. Make `workflow run` train its default `kinecal-v4` recipe in the cloud:
   - the training worker accepts `feature_set=form_stance_arm` and the synthetic recipe fields;
   - cloud gold writes the movement sidecar;
   - synthetic faults are made in the cloud from train-pool reps (`data_pipeline/synthetic.py`) and
     pinned like other gold outputs.
3. Check `promote` on a cloud `kinecal-v4` run.

### PR 6: one gold contract and the exercise registry

1. DBML proposal for the one contract, for team review: every exercise writes `reps` (identity,
   labels, quality), `participant_splits`, `rep_baselines`, and one `features_<exercise>` table.
   The movement sidecar becomes a documented feature table.
2. Gold writes the new tables; keep writing `rep_features.parquet` until the trainer reads them.
3. The trainer joins `reps` and the exercise's feature table on `(recording_id, rep_index)`.
4. Splits: one table for every exercise, test people drawn per dataset with carry-forward
   (`shared/splits.assign_splits`). Datasets without both labels are drawn the same way, not all
   sent to `test`. Columns: `cv_fold`, `source_dataset`, `created_at`; features carry `label_reviewed`.
5. Registry: `ExerciseSpec` joins `exercises/*.json` on `id` with a pipeline-only file (sources and
   movements, joints, feature set, training mode, fault types, gate metric). `EXERCISE_IDS` comes
   from it. `datasets/sources.yaml` replaces `shared/exercise_sources.py`.
6. One `run --exercise <id> --sources …` for every exercise; 5a's exercise route merges into the chain.
7. Update the `gold_schema.dbml` note on cohort-assumed labels: `kinecal-v4` fits them as correct.

### PR 7 onwards: new exercises

Start with UI-PRMD `m07` shoulder abduction and `m10` scaption (labelled; already in the git copy).
Add others as data allows: any rep exercise with labels, or with a healthy cohort plus fault types.
Per exercise:

1. Bronze and silver: seed the source to S3 and pin it; the adapter takes the movement.
2. Gold: its `features_<exercise>` table and registry entry.
3. Training: the trainer accepts the exercise; labelled data trains supervised; unlabelled healthy
   reps train as `assumed_normal` plus synthetic faults for its fault types.
4. Gate: the first model has `baseline_run=null` (ungated); later runs gate against it.
5. Promote, then the backend routes by `exercise_id` (backend team).

## Sources

| Source | Status |
|---|---|
| KINECAL | `STS-5` fetched by Fargate from PhysioNet; balance trials archived by 5a |
| UI-PRMD | `m05` and `m06` seeded from the git copy; other movements seeded the same way. Once every movement in use is in S3, remove the 702 MB git copy |
| YouTube | Downloaded on a laptop, then `seed youtube`; the S3 copy (versioned) is the one to protect |
| App sessions | Landed locally by default (`FRONTEND_LANDING_URI`); point at S3 when the backend deploys |

Deploying: publish the image (`publish_image.py`), review `terraform plan`, then apply. Dev runs
PR 5a's branch; don't apply dev from `main` until it merges. See `infra/DEPLOYMENT.md`.
