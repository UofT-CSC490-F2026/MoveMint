# Data platform refactor: from `a2/` to an exercise-agnostic pipeline

Status: proposal, 2026-11-25. Covers roadmap Step 1 ("make everything exercise-agnostic")
and the cloud pieces of Step 2. Nothing here has been moved or changed yet.

---

## 1. What exists today

```text
BRONZE (raw)                       SILVER (schema v3, exercise-neutral)      GOLD (fs_v1, sit-to-stand only)        MODEL
UI-PRMD m05 *.txt   ─ adapters/ui_prmd ──┐
KINECAL STS-5 skel  ─ adapters/kinecal ──┼─ recordings / pose_frames /   ─ gold.py ─ rep_features (wide, STS cols) ─┬─ a2/models/train.py        (old ladder; the ONLY thing cloud training runs)
YouTube mp4 + json  ─ youtube_pose ──────┘  rep_annotations                         rep_baselines (STS cols)        └─ form-analysis-model/train.py (current kinecal-v2 model; laptop only)
                                                                                     participant_splits
App webcam JSON     ─ frontend.py ─ silver ─ session gold (inference only) ─────────────────────────────────────────── a2/demo/server.py, backend/app/sessions.py (dev)
```

About 8,500 lines of Python plus Terraform. The test baseline on `movemint-kinecal` (2026-11-25):

| Suite | Result | Note |
|---|---|---|
| `a2/pipelines/tests` | 125/126 | `test_youtube_pose` fails on the macOS `/private/var` temp path (environment issue, not a code bug) |
| `a2/infra/tests` | 0/6 import | `botocore` is not installed locally |
| `a2/models/tests` | 35/35 | |
| `form-analysis-model/tests` | 82/82 (3 skipped) | |

### Keep these (they're good and already general)

- **Silver contract**: `Recording.exercise_id`, MediaPipe 33 joint IDs, world coordinates in metres, provenance metadata keys. Nothing in silver is sit-to-stand-specific.
- **`ClinicalDatasetMapper`**: three `map_*` methods, validation, then a write that refuses to overwrite. It's the right interface for every source.
- **`resolve_filesystem`**: the same code reads and writes local paths and `s3://`.
- **Label-free person baselines, participant splits that carry forward, never zero-fill.**
- **Cloud run model**: version-pinned manifest → process → independent verify → `SUCCESS.json` (first writer wins), with one IAM role per stage.

### Problems, most important first

1. **The cloud can't reproduce the model the app uses.**
   - The silver workflow accepts only `clinical` (= UI-PRMD `m05`) and `youtube` (`infra/worker/workflow_worker.py:35`). There's no KINECAL.
   - The training workflow runs `a2.models.train` (`infra/worker/training_worker.py:103-125`), the old rules/logreg/LightGBM ladder. The model being validated and loaded into the server is `form-analysis-model`'s `FormModel` (kinecal-v2), and it's trained only on a laptop.
   - `movement_v2` features (27 extra columns) are computed by `form-analysis-model/form_analysis/movement_data.py` as a local sidecar. They aren't in gold or in the cloud.
2. **Sit-to-stand is hard-coded in about 15 places.** Each of these must become a lookup in an exercise registry:

   | Where | What |
   |---|---|
   | `pipelines/shared/schema.py:15` | `EXERCISE_IDS = {"sit_to_stand"}` |
   | `pipelines/shared/gold_schema.py:18` | `EXERCISE_ALIASES` (STS only) |
   | `pipelines/gold.py:30` | `EXERCISE_ID = "sit_to_stand"` filter |
   | `pipelines/shared/gold_schema.py` | `REP_FEATURES_SCHEMA`: 37 knee/hip/rise/pelvis columns |
   | `pipelines/shared/features.py` | `REQUIRED_JOINTS`, knee/hip signals, `rise_phase`, baselines (`knee_rom_ref_deg` …) |
   | `pipelines/shared/segmentation.py` | knee-angle hysteresis (seated < 120°, standing > 150°) |
   | `pipelines/shared/movement_features.py` | `movement_v2` STS measurements |
   | `pipelines/shared/arm_position.py:17` | `EXERCISES = ("sit_to_stand",)` |
   | `pipelines/adapters/ui_prmd.py:28,31` | `m05_` filename regex, `exercise_id="sit_to_stand"` |
   | `pipelines/adapters/kinecal.py:44,132` | `MOVEMENT = "STS-5"`, hard-coded `exercise_id` |
   | `infra/worker/verify_pipeline_s3.py:55` | `glob("m05_*.txt")` |
   | `infra/scripts/workflow.py:34` | "paired sit-to-stand Kinect files" selector |
   | `infra/worker/gold_worker.py:119` | `== "sit_to_stand"` coverage check |
   | `models/train.py`, `models/augment.py` | STS feature lists and synthetic mistakes |
   | `form-analysis-model/form_analysis/*` | `FORM_FEATURES`, pace/arm/movement checks |

3. **The gold schema is one wide sit-to-stand table.** A hold exercise (tandem stance, single-leg stance) has no knee ROM, rise phase or rep. Its result is *time held + sway*, not correct/incorrect. `GoldRepBaseline` columns are STS-specific too.
4. **YouTube download runs on the laptop.** `prepare youtube` requires every video cached under `a2/data/sample-raw-data/youtube`, then uploads it. That's slow, uses disk and doesn't scale to 20–30+ videos per exercise.
5. **No single command.** A full rerun is `prepare` + `start` four times (silver ×2, gold, training) by hand, with run IDs copied between steps.
6. **Path coupling to `a2/`.** `PROJECT_ROOT = parents[3]`, `a2/envs/.env.configs.local` and `a2/data/...` defaults appear in about 18 non-test files. `form-analysis-model` imports `a2.pipelines.*` and `a2.demo.server`. The backend (on `dev`) imports `a2.pipelines.frontend` and `a2.pipelines.shared.config`. The Dockerfile and `.dockerignore` copy `a2/...`.
7. **Repo weight.** About 750 MB of raw data is tracked in git under `a2/data` (4,405 UI-PRMD files). New raw data should live in S3 landing, not git.

---

## 2. Merge risk: do the move in its own commit, at the right time

`a2/pipelines` is being edited right now on `dev`/`movemint-backend` (frontend.py, gold_schema.py,
rep_screen.py), `final-proj-sts-cue-table`, `final-proj-form-analysis-model`, `movemint-kinecal`
and `a5`. A refactor that moves *and* changes files at the same time will conflict on every one of them.

Plan:

1. **Phase A, pure move (no behaviour change)** in one commit on a new branch off `dev`, after the
   in-flight `a2/pipelines` branches have merged into `dev` (or with a short freeze announced to the team).
   Git's rename detection carries teammates' later edits onto the new paths, because the file contents are unchanged.
2. Do the import rewrite with one mechanical command that anyone can rerun on their own branch after merging:
   `a2.pipelines` → `pipelines`, `a2.models` → `models`, `a2.infra` → `infra`, `a2.demo` → `demo`, plus the matching `a2/...` path strings.
3. Optional: a one-sprint compatibility shim (`a2/pipelines/__init__.py` re-exporting `pipelines`) so
   unmerged branches keep importing. Delete it once everything has merged.
4. **Phase B, generalization** (sections 4–6) goes in normal small PRs on the new layout.

Keep `a2/a2.pdf` and tag the pre-move commit `a2-final` so the assignment submission stays reproducible.

---

## 3. Target layout (Phase A)

```text
MoveMint/
  pipelines/                    # was a2/pipelines: bronze → silver → gold   (python -m pipelines …)
    __main__.py                 # NEW single CLI: run | fetch | silver | gold | train  --exercise X --target local|cloud
    core/                       # was shared/: schema, validation, dataset_mapper, coordinates, calibration, splits, config
    sources/                    # was adapters/ + top-level CLIs: ui_prmd, kinecal, youtube (download+pose), frontend
    exercises/                  # NEW in Phase B: the only place exercise logic lives (section 4)
    tests/
  models/                       # was a2/models: legacy ladder, kept because augment.py and cloud training use it
  form-analysis-model/          # unchanged location; imports rewritten a2.pipelines → pipelines
  demo/                         # was a2/demo (local capture demo; overlaps backend/ on dev)
  infra/                        # was a2/infra: terraform, worker/, scripts/, containers/
  schemas/                      # was a2/diagrams: data-schema.dbml, gold_schema.dbml, README
  datasets/                     # NEW, tracked: small manifests only (sources.yaml, youtube/<exercise>.json)
  config/                       # was a2/envs: .env.configs.local / .dev
  data/                         # was a2/data: local cache, gitignored from now on (existing files stay in history)
  backend/  frontend/  docs/
  a2/                           # a2.pdf, CLAUDE.md, gold-pipeline-context.md (assignment record only)
```

`PROJECT_ROOT` becomes `parents[2]`, and every default path drops the `a2/` prefix. The repo's
`AGENTS.md` "Data" section and `a2/CLAUDE.md` need their paths updated at the same time.

---

## 4. Exercise-agnostic design (Phase B)

### 4.1 An exercise registry

```python
# pipelines/exercises/base.py
@dataclass(frozen=True)
class ExerciseSpec:
    exercise_id: str                 # "sit_to_stand", "tandem_stance", "shoulder_abduction"
    kind: Literal["rep", "hold"]
    aliases: frozenset[str]          # replaces EXERCISE_ALIASES
    required_joints: tuple[int, ...] # replaces REQUIRED_JOINTS
    feature_set_version: str         # "sts_fs_v1", "hold_fs_v1", ...
    feature_schema: pa.Schema        # this exercise's feature columns only
    baseline_features: tuple[str, ...]
    segment: Callable[[Signals], list[Segment]]       # reps (state machine) or holds (stable-pose window)
    compute_features: Callable[[Signals, Segment], dict]
```

`pipelines/exercises/__init__.py` holds `REGISTRY = {spec.exercise_id: spec for spec in (...)}`.
`EXERCISE_IDS` becomes `frozenset(REGISTRY)`. Sit-to-stand is the first entry, built from today's
`features.py`, `segmentation.py`, `movement_features.py` and `arm_position.py`, with **identical outputs**:
the existing gold tests are the regression check.

### 4.2 Sources map their own movement codes to exercise IDs

```yaml
# datasets/sources.yaml
ui_prmd:  { adapter: ui_prmd,  movements: { m05: sit_to_stand, m07: shoulder_abduction } }
kinecal:  { adapter: kinecal,  movements: { STS-5: sit_to_stand, Semi-Tandem-Balance: semi_tandem_stance,
                                            Tandem-Balance: tandem_stance, Unilateral-Stance-Eyes-Open: single_leg_stance } }
youtube:  { adapter: youtube,  manifest_dir: datasets/youtube/ }   # one manifest per exercise
```

This replaces the `m05_` regex, `MOVEMENT = "STS-5"` and the `m05_*.txt` verifier glob.

### 4.3 Gold schema split (needs team review: proposals G33–G35)

| Table | Grain | Columns |
|---|---|---|
| `GoldSegment` (shared, every exercise) | one row per rep **or** hold | `recording_id, segment_index, exercise_id, segment_kind (rep\|hold), participant_id, source_dataset, sensor, camera_view, label_correct (nullable for unlabelled holds), label_source, label_reviewed, start_ms, end_ms, duration_ms, n_frames, detection_rate, is_usable, exclusion_reason, was_resampled, feature_set_version, pose_model_version, gold_run_id` |
| `GoldFeatures` (one per exercise) | same keys | the columns in `ExerciseSpec.feature_schema` only. For sit-to-stand, today's columns unchanged |
| `GoldBaseline` (long format) | person × exercise × feature | `participant_id, exercise_id, baseline_version, feature_name, ref_value, ref_max, n_used, method` |
| `GoldParticipantSplit` | one row per person, **shared across exercises** | unchanged. A KINECAL test person stays test for every exercise, so a multi-exercise model can't leak |
| `GoldPrediction` | run × segment | `rep_index` → `segment_index`, plus `exercise_id` |

- Silver: add `segment_kind` to `RepAnnotation` (default `rep`), and allow a hold segment to carry an outcome rather than only `correct` (proposal G33).
- **Compatibility:** a `rep_features_view(exercise="sit_to_stand")` helper joins `GoldSegment` + `GoldFeatures` back into today's `REP_FEATURES_SCHEMA`, so `form-analysis-model` and the kinecal-v2 artifacts keep working unchanged.
- Hold features (first cut, all computable from MediaPipe world landmarks): `hold_duration_ms` (until a foot moves or the arms reach out), `sway_rms_norm` and `sway_path_norm` (trunk relative to feet, in body lengths; `movement_v2.standing_sway_norm` already does this), `foot_offset_norm` (heel–toe distance for tandem), `step_out` (bool), `arm_abduction_max_deg`.

### 4.4 Backend contract (rep vs hold)

`POST /sessions` routes by `exercise_id` → `REGISTRY[exercise_id]`. The result type follows `spec.kind`:
`{"kind": "rep", "reps": [...features, score...]}` or `{"kind": "hold", "holds": [{"duration_ms", "sway", "step_out", ...}]}`.
The payload contract (`adapters/frontend.py:75`) already checks `exercise_id`, so it accepts new IDs as soon as they're registered.

---

## 5. S3 layout by exercise

Today the cleaned bucket is run-centric (`runs/<run_id>/attempts/<uuid>/<dataset>/`) and the exercise
is invisible. Proposed (bucket names unchanged: raw = landing, cleaned = silver/gold/models):

```text
raw bucket
  landing/<source>/<exercise_id>/<run_id>/sources/…  request.json      # datasets, YouTube fetch output
  landing/sessions/<exercise_id>/<participant_id>/<session_id>.json   # app uploads
cleaned bucket
  silver/<exercise_id>/<source>/runs/<run_id>/attempts/<uuid>/…  SUCCESS.json
  gold/<exercise_id>/runs/<run_id>/…                             SUCCESS.json
  gold/_splits/<split_version>/runs/<run_id>/participant_splits.parquet
  models/<exercise_id>/runs/<train-run_id>/model.joblib, model_card.json, eval.json  SUCCESS.json
```

- Keep the attempt/verify/`SUCCESS.json` semantics exactly as they are.
- IAM becomes simpler: the silver role writes `silver/*`, gold writes `gold/*`, training writes `models/*`, instead of matching run-ID prefixes. Change `modules/workflow/iam.tf` and its `tftest`.
- To serve "the latest accepted model for exercise X", read `models/<exercise_id>/` and pick it by `SUCCESS.json`. Never pick by listing attempt folders.

---

## 6. Cloud-first pipeline

### 6.1 Move YouTube download into the cloud

Add a **fetch** stage (Fargate task, same workflow image + `yt-dlp`): input = a reviewed manifest
(`datasets/youtube/<exercise>.json`), output = videos + sidecars in `landing/youtube/<exercise_id>/<run_id>/`,
with SHA-256 checksums in the request manifest. The existing YouTube pose workflow then pins those
objects as it does today. A Step Functions `Map` state runs one pose task per video in parallel.

Risks to check in a dev spike before building on it:
- **YouTube often blocks AWS IP ranges** ("Sign in to confirm you're not a bot"). If it does, keep a fallback: `fetch --target local` downloads on a laptop and uploads straight to landing, with no long-term local cache.
- **Retention**: keep landmarks, not footage. Add a lifecycle rule to expire `landing/youtube/*` videos about 30 days after the pose run is accepted. `video_uri` is "retained only when permitted".
- The network module allows HTTPS-only egress, which is enough for yt-dlp.

### 6.2 KINECAL straight from PhysioNet

`pipelines/kinecal.py` already lists and downloads from the public PhysioNet S3 bucket (CC0).
Run it inside the fetch task, so KINECAL never touches a laptop. Add `kinecal` to `SILVER_DATASETS`.

### 6.3 Training takes the exercise as a parameter

- Point the training worker at `form-analysis-model`'s trainer (the real model). Keep `a2.models.train`
  as an optional `--trainer ladder` for comparison.
- Request: `{"dataset": "training", "exercise_id": "sit_to_stand", "gold_run": …, "experiment": …}`.
  Output goes to `models/<exercise_id>/runs/<run_id>/`. Each exercise retrains on its own.
- These models are small sklearn/LightGBM models, so Fargate CPU is enough. No GPU or Modal is needed for this.
- Fold `movement_v2` into gold (as sit-to-stand's `GoldFeatures`) so the cloud has the same inputs as the laptop.

### 6.4 One command for the whole chain

```sh
python -m pipelines run --exercise sit_to_stand --sources ui_prmd kinecal youtube --target cloud --previous-split gold-…
#   fetch → silver (per source) → gold → train → print SUCCESS.json URIs
python -m pipelines run --exercise sit_to_stand --target local     # same functions, local filesystem
```

v1 is a client-side orchestrator that calls the existing `prepare`/`start --wait` and passes run IDs
forward. A parent Step Functions state machine can come later if you need it.

---

## 7. Next exercises (start data now)

The repo already holds raw files for **all 10 UI-PRMD movements** (`a2/data/sample-raw-data/UI-PRMD`, `m01`–`m10`,
440 files each, correct and incorrect). The public **KINECAL** release has these folders per participant:
`STS-5`, `Semi-Tandem-Balance`, `Tandem-Balance`, `Unilateral-Stance-Eyes-Open/Closed`,
`Quiet-Standing-*`, `Get-Up-And-Go`, `3m-walk` (older fallers and non-fallers included).

| Pick | Kind | Data in hand | Why |
|---|---|---|---|
| **Tandem / semi-tandem stance** | hold | KINECAL (same adapter, change the movement folder) | Classic senior balance test. It's the hold type that proves the generalization. No form labels: use `assumed_normal` plus faller and non-faller groups |
| **Standing shoulder abduction** (UI-PRMD `m07`) | rep, upper body | UI-PRMD (same adapter, change the regex), correct/incorrect labels | First labelled non-STS rep. It exercises elbow and wrist joints, which the current 12-joint subset already includes |
| **Heel raises** or **mini squat** | rep | none yet | Start collecting senior YouTube clips now (data is the slowest part). Manifest template: `datasets/youtube/heel_raise.json` |

Check: confirm the UI-PRMD movement numbering (`m07` = shoulder abduction) against the dataset README before writing the adapter mapping.

---

## 8. Order of work

| # | Task | Tag | Size |
|---|---|---|---|
| 0 | Install `botocore` in dev env; fix `/private` path in `test_youtube_pose` | infra | S |
| 1 | Phase A move + import rewrite + Dockerfile/.dockerignore + path defaults; all suites green | data | M |
| 2 | `ExerciseSpec` registry; move STS code into `exercises/sit_to_stand/` with identical gold output | data | M |
| 3 | `datasets/sources.yaml`; UI-PRMD and KINECAL movement maps; verifier glob from the map | data | S |
| 4 | Gold schema proposals G33–G35 → team review → `GoldSegment` / `GoldFeatures` / long baseline + compat view | data | L |
| 5 | S3 prefixes by exercise + IAM + tftests | s3 | M |
| 6 | Training worker → form-analysis-model trainer, `exercise_id` param; `movement_v2` into gold | cloud | M |
| 7 | Fetch stage (yt-dlp spike first, KINECAL second); `pipelines run` orchestrator | cloud | M |
| 8 | Tandem stance (hold) end to end; shoulder abduction (rep) silver + gold | data | M |
| 9 | Backend routes by `exercise_id`, rep vs hold results | backend | M |

Steps 2–3 and 5–7 don't depend on each other once step 1 has merged.
