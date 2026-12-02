# Cloud pipeline decisions

Why the cloud data pipeline ([infra/WORKFLOW.md](../infra/WORKFLOW.md)) is built the way it is.
Newest first within each phase. Results of the first cloud runs:
[cloud-training-results.md](cloud-training-results.md).

## Phase 2 (2026-11-28)

| Decision | Why | Rejected |
|---|---|---|
| 2026-11-29: Option A, keep the separate exercise gold (`exercise_gold.py`, `exercise_v5`); replaces the one gold contract below. Splits are per (person, exercise) with the shared `assign_splits` rule | Its correctness problems (splits, provenance, versions, CV leakage, null labels, mixed grains) were fixed in place | One gold contract (PR 6): cleaner tables, but a large refactor of code. Revisit at about 5+ exercises |
| One gold contract: shared `reps`, splits and baselines, one feature table per exercise | One split, baseline, label and quality rule for every exercise; a new exercise adds only its feature table and config; the trainer already joins a base table and the movement sidecar | Two contracts (5a): separate splits, baselines, workers and `run` paths, and a clash on `movement_features.parquet`. One wide table: mostly null columns, so null checks mean nothing. Long format: loses column types, training has to pivot |
| Rep exercises only; balance trials are not trained | The model gives form feedback, so it needs reps with faults to learn. KINECAL has no hold time: `start_end.csv` is a fixed 0–20 s window (checked on 6 participants, fallers included); `sway_metrics.csv` holds sway measures, not labels | A one-class balance model: it can flag an unusual trial but not say what is wrong |
| Second exercise: UI-PRMD `m07` shoulder abduction (built, with REHAB24 Ex1); side leg raise from REHAB24 Ex4 | Labelled, already in the git copy, fine for seniors as a warm-up. Arm raises appear in other datasets too: KIMORE lifting arms (scores), REHAB24-6 arm abduction (labels), InfiniteRep front raises and delt flys, RepCount front raise, maybe MobiPhysio "abduction" | UI-PRMD has no shoulder press. Calf raise needs heel and foot joints outside the 12 shared ones |
| Unlabelled healthy reps train as `assumed_normal` plus synthetic faults | How `kinecal-v4` trains: cohort reps as correct, faults weighted 0.3, scored on real reps only | No labels at all: nothing to learn faults from |
| Test people drawn per dataset with carry-forward, one split table for all exercises | Same rule as sit-to-stand; a person has one role everywhere, so no leakage across exercises | 5a's hash split: no test people guaranteed in a small dataset (UI-PRMD has 10). Revisit with more data |
| `a2/` move with no shim; same-day follow-up PR into `final-proj-form-analysis-model` | A shim needs Python files in `a2/`, which keeps only `a2.pdf`; deep imports would need `sys.modules` aliasing | A temporary re-export shim |
| `data_pipeline/`, not `data-pipeline/` | A Python package name can't contain a hyphen | |
| Base the move on `main` after 5a merges | A pure rename is easy to review; files 5a adds would otherwise stay under `a2/` | Basing the move on 5a, or cherry-picking its adapters |
| A2 ladder kept only in tag `a2-final`; `augment.py` → `data_pipeline/synthetic.py` | Nothing outside `a2/models/` imports the ladder. Synthetic reps are a gold table in the DBML, and 5b needs them made and pinned in the cloud | `data_pipeline/models/` (keeps dead code); `form_analysis/` (synthetic faults are a gold output) |
| One tag: `a2-final` on `origin/a2` (669988c) | What was submitted with `a2.pdf`; the move PR's parent already records the pre-move state | A second `pre-move` tag |
| Registry joins `exercises/*.json` on `id`; pipeline fields in a separate file | One list of exercises for the app and the pipeline; `exercise.schema.json` forbids extra fields, and the frontend and backend validate it | Adding pipeline fields to `exercises/*.json` |
| The pose model is downloaded in the Dockerfile with a pinned SHA-256 | The image no longer depends on a gitignored local file | Copying `a2/models/pose_landmarker_full.task` |

## Phase 1 (2026-11)

| Decision | Why |
|---|---|
| Cloud first; move `a2/` later | Phase 1 touches almost only `a2/infra/`, so it doesn't conflict with other branches |
| Cloud training runs `form-analysis-model`, not the A2 ladder | The app uses it; nothing else used the ladder (checked across active branches) |
| Verify retrains and requires identical outputs | The trainer is deterministic; stronger than the ladder's spot checks |
| Gate against a frozen baseline run, ±0.05 | A2 stage ⑤; about 2 reps of slack; a failed gate succeeds, recorded as rejected. Tighten as test sets grow |
| Reference reps chosen by label | Stands in for the app's clinician-approved baseline session |
| Parent state machine, not EventBridge rules on `SUCCESS.json` | Choosing the next run's inputs needs state and compute that EventBridge lacks; one execution per chain with built-in retries and history |
| Keep the workflow guarantees | Version-pinned requests, a separate verify, write-once `SUCCESS.json`, one IAM role per stage |
| YouTube downloaded on a laptop, then seeded to S3 | YouTube blocks AWS IPs; cookies or proxies would break its terms. Every later run pins the S3 copy |
| Raw data in S3 only | Remove the 702 MB UI-PRMD git copy once seeded (done: `data/` is no longer in git); YouTube can't be re-downloaded, so its S3 copy is the one to protect |
| S3 by exercise only for `models/<exercise>/` | `runs/<run_id>/` is the immutable record and carries `exercise_id`; moving silver and gold would churn every IAM path |
| Promote copies into git; the app loads models from git | No serving infrastructure needed yet; the same command can later write `models/<exercise>/current.json` |
| `clinical_compute` retired; its cluster `moved` into `modules/network` | The silver workflow replaced it; `moved` blocks avoid a recreate |
| About 6 mid-size PRs, one theme each | Easier to review than one PR per step; the move and risky spikes stay alone |

Lessons from dev runs: verify needed a 60-minute limit; PhysioNet fetches needed kept-alive
connections (about 15× faster); the laptop chain broke on expired credentials, sleep and network
drops, which led to the cloud chain.
