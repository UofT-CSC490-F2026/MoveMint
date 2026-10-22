# Agent Context: Silver → Gold Pipeline and Sit-to-Stand Models

Build guide for an agent. Work through the steps in order. After each step,
check its **Done when** line before moving on. Scope is `a2/` only. The exercise
is sit-to-stand (UI-PRMD `m05`), and the target is a binary label: correct vs
incorrect rep. The data has no mistake-type labels, so there is no `RepMistake`
table and no per-mistake detectors yet.

Sources:
- `a2/diagrams/gold_schema.dbml`: the gold spec (tables, keys, notes).
- `a2/diagrams/data-schema.dbml`: the silver spec.
- `a2/gold-pipeline-context.md`: design rationale (model ladder, split rules, why one row = one rep). Read it for the *why*. This file is the *how*.

`gold_schema.dbml` is the source of truth for gold columns, types and nullability. It
already includes the agreed review changes (G1–G17, G19–G21 in `a2/diagrams/README.md`).
Deployment is MediaPipe on laptop webcams, so every feature must be computable from
MediaPipe world landmarks; no Kinect-only features. Don't edit the DBML without the
team. Log any new inconsistency in `a2/diagrams/README.md` (for humans, not instructions).

---

## Ground truth about the silver inputs

| Location | Contents | Use in gold v1 |
|---|---|---|
| `a2/data/sample-clean-data/ui_prmd/` | **Segmented.** 200 recordings = 200 reps (1 rep per recording, `rep_index=0`, frames `[0, frame_count)`), 100 correct and 100 `_inc` (incorrect), 10 participants `ui-prmd:s01..s10`, 44–145 frames at 30 Hz | **Only gold input** |
| `a2/data/clean-new-run/ui_prmd/` | **Unsegmented.** 20 full recordings (639–1310 frames), **0 rep annotations** | Not used. Same reps as above, no labels. Possible later use: checking an automatic rep counter (about 10 reps per recording) |
| `a2/data/sample-clean-data/youtube/` | From `adapters/youtube_pose.py`: 3 clips, **10 reviewed reps, all `correct=True`**, 3 participants (`youtube:unknown:<video_id>`, grouped by video), 5965 frames, **14% `pose_detected=False`**, 33 MediaPipe joints with visibility/presence, real PTS timestamps (~30 fps but not guaranteed), reps are windows inside a clip (`start_frame` > 0), `exercise_id="sit_to_stand"` | **Gold input** (features + baselines). **Not trained on** in v1 because it has only one class; used as an external false-alarm check (Step 6) |

### Multi-source rules (apply to every dataset, current and future)
- Gold reads **every** dataset folder under the silver base (`<base>/<dataset_name>/` containing the three Parquet files), or the ones passed with `--datasets`. No code path may assume UI-PRMD.
- Silver v3 adapters all write the canonical `sit_to_stand` (`EXERCISE_IDS` in `shared/schema.py`). Still canonicalize through `EXERCISE_ALIASES = {"sit-to-stand": "sit_to_stand", "sit_to_stand": "sit_to_stand"}` in `shared/gold_schema.py` so old v2 files read correctly. Unknown IDs fail loudly.
- Use only the **12 joints common to all sources** (11–16, 23–28), selected by `joint_id`. Extra MediaPipe joints are ignored.
- **Time comes from `timestamp_ms`**, never from an assumed 30 Hz: derivatives use `np.gradient(signal, t_s)`. Before Savitzky–Golay, check that the frames are close to uniform (frame-interval spread ≤ 20% of the median); if not, resample to a uniform grid at the median interval first.
- A joint counts as present when it is finite **and** its `visibility` is null or ≥ `MIN_VISIBILITY` (0.5, import from `shared/schema.py`). Kinect has null visibility; MediaPipe supplies it.
- `pose_model_version` = the silver metadata key `pose_model_version` + `|silver_v<schema_version>`. Silver v3 requires it on every dataset (`REQUIRED_METADATA_KEYS`). Fail if it is missing.
- Participant IDs are already dataset-qualified (`ui-prmd:`, `youtube:`). Keep them as they are, and never merge participants across datasets.

Each silver directory holds `recordings.parquet`, `pose_frames.parquet` and
`rep_annotations.parquet` (schema version 3, provenance in Parquet key-value metadata).
v3 adds `PoseFrame.hip_world_offset` (pre-centring hip midpoint; Kinect only, null for
MediaPipe), `RepAnnotation.label_source` / `reviewed`, and required metadata keys
(`sensor`, `pose_model_version`, `timestamp_source`, `segmentation`, ...). See
"Silver contract" in `a2/pipelines/README.md`. Skip datasets whose `segmentation` is `none`.

Facts about the data:
- `world_landmarks` hold **12 joints**: 11/12 shoulders, 13/14 elbows, 15/16 wrists, 23/24 hips, 25/26 knees, 27/28 ankles. They are in metres, MediaPipe axes (**x right, y down, z away**), **re-centred on the hip midpoint every frame**, so the hip midpoint is always about (0,0,0).
- Every frame has `pose_detected=True`. Write the code so it handles False and missing joints anyway, because MediaPipe/YouTube data will have them.
- `exercise_id` is `"sit_to_stand"` in every v3 dataset.
- Episodes **start standing** (ankle about 0.7 m below the hips in frame 0).
- `image_landmarks` and visibility/presence are null (UI-PRMD).
- Rep boundaries come from the dataset's own segmented files, the same method for correct and incorrect, so segmentation doesn't leak the label.

---

## Repository conventions (match them)

- Python 3.12, run as modules from the repository root: `python -m a2.pipelines.<x>`.
- Code style: follow `a2/pipelines/clinical.py` and `a2/pipelines/shared/*`. That means short module docstrings, pyarrow schemas with `nullable=` flags, and validation that raises `ValueError("<path>: <message>")`. CLIs use `argparse` + `logging` and return exit status 1 on failure.
- Storage goes through `resolve_filesystem()` (`a2/pipelines/shared/dataset_mapper.py`), so the same code works for local paths and `s3://`.
- Writes use zstd, **refuse to overwrite existing files**, and are not atomic. Keep the same behaviour.
- Config precedence is CLI > process env > `a2/envs/.env.configs.local`, with relative paths resolved from the repository root (`_location` in `shared/config.py`).
- Tests use `unittest` and follow the `sys.path.insert` pattern from `a2/pipelines/tests/test_local_runner.py`. Run with `python -m unittest discover -s a2/pipelines/tests -v`.
- Never zero-fill. A missing joint makes the dependent feature NULL.
- Plain Parquet + Python is enough at this scale. No warehouse or DuckDB dependency is needed.

---

## Target file layout

```
a2/pipelines/
  gold.py                    # CLI: silver -> gold tables
  shared/gold_schema.py      # Arrow schemas, GOLD_SCHEMA_VERSION="1", FEATURE_SET_VERSION="fs_v1"
  shared/features.py         # per-rep signal + feature computation (numpy/scipy)
  shared/splits.py           # deterministic participant split
  shared/gold_validation.py  # checks before writing
  tests/test_gold_features.py
  tests/test_gold_pipeline.py
a2/models/
  __init__.py
  train.py                   # CLI: LOSO CV + final test, predictions + report
  rules.py                   # rules_v1
  evaluate.py                # per-participant metrics
  README.md
  reports/                   # <run_id>.md, <run_id>.json (generated)
  tests/test_train.py
a2/data/gold/ui_prmd/        # rep_features.parquet, rep_baselines.parquet, participant_splits.parquet
a2/data/gold/predictions/    # <timestamp>.parquet
```

---

## Step 1: Dependencies and config

1. Add these to the root `requirements.txt` (`pyarrow==26.0.0` is already there):
   `numpy==2.2.4`, `pandas==2.2.3`, `scipy==1.15.2`, `scikit-learn==1.6.1`, `lightgbm==4.6.0`.
   On macOS, LightGBM needs OpenMP (`brew install libomp`). Document this in `a2/models/README.md`.
2. Add these keys to `a2/envs/.env.configs.local`:
   ```
   GOLD_INPUT_URI=a2/data/sample-clean-data
   GOLD_OUTPUT_URI=a2/data/gold
   GOLD_SPLIT_SEED=490
   GOLD_N_TEST_PARTICIPANTS=2
   ```
   `PipelineConfig.load` ignores unknown keys, so the silver pipeline keeps working.
3. In `shared/config.py`, move the file-parsing loop out of `PipelineConfig.load` into
   a private `_read_settings(path, keys)` and reuse it. Then add a frozen
   `GoldConfig(input_uri, output_uri, split_seed=490, n_test_participants=2)`
   with `load(path=LOCAL_CONFIG, *, environ=None, overrides=None)` and the same
   precedence and validation style. Seed: an int ≥ 0. n_test: an int ≥ 1.

**Done when:** the existing tests still pass and `GoldConfig.load(environ={})` returns
the local defaults (add a test).

---

## Step 2: Gold schemas (`shared/gold_schema.py`)

Write Arrow schemas with **exact DBML types and nullability** for:
- `REP_FEATURES_SCHEMA` (GoldRepFeatures)
- `REP_BASELINE_SCHEMA` (GoldRepBaseline)
- `PARTICIPANT_SPLIT_SCHEMA` (GoldParticipantSplit), including `source_dataset`. `split_role` is a string limited to `train_pool` / `test`, and `created_at` is `pa.timestamp("us", tz="UTC")`.
- `REP_PREDICTION_SCHEMA` (GoldRepPrediction), including `feature_set_version`, `split_version` and `gold_run_id`. `eval_role` is a string limited to `cv_validation` / `test` (`EvalRole`).

Enums are stored as strings; validate their allowed values in `gold_validation.py`.

Each schema carries metadata `{b"gold_schema_version": b"1"}`, the same pattern as
`_SCHEMA_METADATA` in `shared/schema.py`. Skip GoldRepSequence; it's out of scope.

**Done when:** the schemas import and a test confirms field names match the DBML column lists.

---

## Step 3: Feature computation (`shared/features.py`)

Input: one rep is the PoseFrame rows with `start_frame <= frame_index < end_frame`
for that `recording_id`, sorted by `frame_index`. **Select joints by `joint_id`, never by
list position.**

Constants:
```
REQUIRED_JOINTS = (11, 12, 23, 24, 25, 26, 27, 28)
UP = (0, -1, 0)          # y is down in MediaPipe world coordinates
MIN_DURATION_MS = 500    # use duration, not frame count; frame rates vary by source
MIN_VISIBILITY = 0.5     # applied only when visibility is non-null
MIN_DETECTION_RATE = 0.9
SAVGOL_WINDOW = 7; SAVGOL_ORDER = 2
```
Take time from `timestamp_ms` (seconds = ms / 1000), not from a hard-coded rate.

Procedure:
1. Build an `(n_frames, 33, 3)` float array filled with NaN, then fill the joints present in each frame.
   A frame is *usable* when `pose_detected` is true and every `REQUIRED_JOINT` is finite.
2. `detection_rate = usable / n_frames`. Run quality rules in this order:
   `rep_duration_ms < MIN_DURATION_MS` → `too_short`; `detection_rate < MIN_DETECTION_RATE` → `low_detection_rate`;
   a required joint absent in every frame → `missing_joint`. Unusable reps stay in the table
   with `is_usable=False` and `exclusion_reason` set. Compute what you can for them and leave the rest NULL.
3. Compute signals on usable frames only. Linearly interpolate **short interior gaps (≤ 3 frames)**;
   never extrapolate. Smooth each angle and height signal with
   `scipy.signal.savgol_filter(window=min(7, largest odd ≤ n), polyorder=2)`. If n < 5, don't smooth.
4. `angle(a, b, c)` = degrees between vectors `a−b` and `c−b`, using `arccos(clip(cos, -1, 1))`.

| Feature | Definition |
|---|---|
| `rep_duration_ms` | `end_ms - start_ms` from RepAnnotation |
| knee signal | mean of angle(23,25,27) and angle(24,26,28) |
| `knee_angle_min_deg`, `knee_angle_max_deg`, `knee_rom_deg` | min, max, max − min of the smoothed knee signal |
| `knee_peak_velocity_dps` | `max(abs(np.gradient(knee, t_s)))` |
| `time_to_peak_flexion_frac` | `argmin(knee) / (n-1)` (deepest bend). Reps start and end standing, so argmax would sit at 0 or 1 |
| hip signal | mean of angle(11,23,25) and angle(12,24,26) |
| `hip_angle_min_deg`, `hip_angle_max_deg`, `hip_rom_deg` | min, max, max − min |
| `trunk_lean_max_deg` | max angle between `shoulder_mid − hip_mid` and `UP` |
| `pelvis_rise_m` | The hips are the origin every frame, so use the hip height above the ankles: `h = ankle_mid_y` (positive, y down); `max(h) − min(h)` |
| `knee_asymmetry_mean_deg`, `_max_deg` | mean / max of `abs(left_knee − right_knee)` |
| `jerk_norm` | Dimensionless jerk of smoothed `h(t)`: `log(T^5 / A^2 * ∫ (d³h/dt³)² dt)`, with T = duration in s and A = `pelvis_rise_m`. NULL if A < 1e-3 |
| `knee_rom_pct_of_baseline`, `rep_duration_ratio_to_baseline` | filled in Step 4; NULL if there's no baseline |
| `n_frames`, `detection_rate`, `is_usable`, `exclusion_reason` | from steps 1–2 |

`trunk_lean_max_deg` is relative to the camera vertical (world axes are camera-aligned, not
gravity-aligned). Webcam tilt adds a constant offset; v1 only documents this, no tilt correction.

Versioning columns:
- `feature_set_version = "fs_v1"`. Bump it if any constant or formula changes.
- `pose_model_version` comes from silver metadata: `f"{metadata['pose_model_version']}|silver_v{schema_version}"`.
- `gold_run_id = f"gold-{UTC yyyymmddTHHMMSSZ}-{sha256(silver file paths+sizes)[:8]}"`.

Denormalized from Recording: `exercise_id`, `participant_id`, `source_dataset`.
`sensor` from the silver `sensor` metadata key (required in v3; fail if missing).
From RepAnnotation: `label_correct = correct`, `label_source = label_source`, `label_reviewed = reviewed`.

**Done when:** unit tests pass on synthetic landmarks:
- A straight vertical leg gives a knee angle of 180°, and a 90° bend gives 90° (±0.5°).
- An upright trunk gives lean 0° and a trunk tilted 30° forward gives 30°.
- Dropping joint 25 from every frame gives knee features NULL, `is_usable=False` and `missing_joint`.
- A 10-frame rep is marked `too_short`.

---

## Step 4: Baselines and splits

### `GoldRepBaseline` (`build_baselines` in `features.py`)
- `baseline_version="bl_v1"`, `baseline_method="participant_median_all_reps"`.
- Per `(participant_id, exercise_id)`: the median over **usable** reps of `knee_rom_deg`,
  `hip_rom_deg`, `trunk_lean_max_deg` and `rep_duration_ms`. Record `n_reps_used`.
- **No labels used.** This counts as label-free per-person calibration, so computing it for test
  participants is allowed (in deployment it's a short calibration set or a physio-set target).
- Then fill `knee_rom_pct_of_baseline = knee_rom_deg / knee_rom_ref_deg` and
  `rep_duration_ratio_to_baseline = rep_duration_ms / rep_duration_ref_ms` on each rep row
  (NULL if the reference is NULL or 0).

### `GoldParticipantSplit` (`shared/splits.py`)
- `assign_splits(participants, *, seed=490, n_test=2, split_version="split_v1", previous=None)`:
  1. Splits are assigned **within each `source_dataset`**, so every dataset gets its own test participants.
  2. Only datasets whose participants have both labels are split normally: sort the IDs, draw `n_test` into `test` with `numpy.random.default_rng(seed)`, and put the rest in `train_pool`.
  3. A dataset with a single class (YouTube today) puts all its participants in `test`. They're never trained on, and they serve as the false-alarm check.
  4. Number `cv_fold` over all train_pool participants across datasets (one per fold = **LOSO**). `cv_fold` is NULL for `test`.
- **Stable when new data arrives:** when `previous` (the last split table for this `split_version`) is given, existing participants keep their role. New participants are added, and new train_pool participants get the next `cv_fold` numbers. Changing an existing participant's role requires a new `split_version`. That keeps the old test set untouched, so the reported test results stay honest.
- Deterministic for a given seed, ID set and `previous`. Every participant appears exactly once.
- **Never put split columns on rep rows.** Training joins on `participant_id`.

**Done when:** tests show the split is deterministic, that no participant is in both roles, that there are 2 test + 8 train_pool for 10 IDs, and that the baseline ignores `label_correct` (shuffling the labels doesn't change the baselines).

---

## Step 5: Gold CLI (`a2/pipelines/gold.py`) + validation

```
python -m a2.pipelines.gold [silver_base] [--output DIR] [--datasets ui_prmd youtube]
       [--seed N] [--n-test N] [--previous-split RUN_DIR] [--config PATH] [--env-only]
```
**Output layout (so reruns with new data don't hit the overwrite refusal):**
`<output>/<gold_run_id>/{rep_features,rep_baselines,participant_splits}.parquet`. Each table covers
all the datasets in the run, with a `source_dataset` column. `<output>/LATEST` is a one-line text
file naming the newest run, written last and only after success. By default, `--previous-split`
reads the split from `LATEST`, so roles carry forward between runs.
The defaults come from `GoldConfig`. Mirror `clinical.py`: same `main(argv)` and `run_gold(config)`,
same logging, and exit status 1 on any exception.

`run_gold`:
1. For each selected dataset, read `<silver_base>/<dataset>/{recordings,pose_frames,rep_annotations}.parquet` through `resolve_filesystem`.
   Skip and warn on a dataset with 0 rep annotations (for example, the unsegmented set). Fail if no dataset has any.
2. Canonicalize `exercise_id` with `EXERCISE_ALIASES` and keep `sit_to_stand`.
3. For each rep annotation, slice its frames and compute features (Step 3).
4. Build baselines, fill the relative features, then assign splits (Step 4).
5. Validate (`shared/gold_validation.py`):
   - PK uniqueness: `(recording_id, rep_index, feature_set_version)`, `(participant_id, split_version)` and `(participant_id, exercise_id, baseline_version)`.
   - Every feature row matches exactly one silver annotation on `(recording_id, rep_index)`, and `label_correct`, `label_source`, `label_reviewed` equal the silver values.
   - Every feature-row participant has exactly one split row. No participant has two roles.
   - Non-null fields are non-null, floats are finite, `0 <= detection_rate <= 1`, and `0 <= *_frac <= 1`.
6. Build the tables with `pa.Table.from_pylist(..., schema=...)`, run `validate(full=True)`, and add provenance
   metadata (`gold_run_id`, silver input path, silver schema_version, constants, each dataset's `timestamp_source` and how many reps were resampled, and the datasets skipped with the reason, such as `segmentation=none`).
7. Write to `<output>/<gold_run_id>/`. Check all three paths **before** writing, refuse if any exist, then update `LATEST`.

**Done when** (with the current data):
- `python -m a2.pipelines.gold` writes **210** feature rows: ui_prmd 200 (100/100) + youtube 10 (all true; some may come out `is_usable=False` because of the 14% missed detections).
- There are **13** baseline rows and **13** split rows: ui_prmd 2 test + 8 train_pool; youtube 3 test (single class).
- Rerunning with an extra synthetic dataset keeps every existing participant's role.
- Writing to an existing run directory exits 1 with "Output already exists".
- An end-to-end test on a tiny synthetic silver set in a tempdir passes.

---

## Step 6: Models (`a2/models/`)

The model ladder is from simplest to most complex. The point is to measure whether
added complexity buys anything over a threshold baseline (see the rationale doc).

### Data loading
Read `rep_features` + `participant_splits` (`split_version="split_v1"`), join on
`participant_id` and keep `is_usable`. The target is `y = label_correct` (1 = correct).

### Feature sets
- `raw`: `rep_duration_ms, time_to_peak_flexion_frac, knee_angle_min_deg, knee_angle_max_deg, knee_rom_deg, knee_peak_velocity_dps, hip_angle_min_deg, hip_angle_max_deg, hip_rom_deg, trunk_lean_max_deg, pelvis_rise_m, knee_asymmetry_mean_deg, knee_asymmetry_max_deg, jerk_norm`
- `relative`: `raw` + `knee_rom_pct_of_baseline, rep_duration_ratio_to_baseline`

### Models (`model_name`)
| Name | Definition |
|---|---|
| `rules_v1` (`rules.py`) | Baseline. For each rule feature in `knee_rom_deg, trunk_lean_max_deg, knee_asymmetry_max_deg, rep_duration_ms` (the `relative` set swaps in `knee_rom_pct_of_baseline` and `rep_duration_ratio_to_baseline`), learn a threshold and direction on the **training fold only** by maximizing balanced accuracy over the candidate midpoints. `predicted_proba_correct` = fraction of rules passed, `predicted_correct` = all rules pass, `threshold = 1.0`. Report the learned thresholds; they serve as a shippable config. |
| `logreg` | Main model. `Pipeline([SimpleImputer(strategy="median"), StandardScaler(), LogisticRegression(C=1.0, class_weight="balanced", max_iter=1000)])` (L2-regularized), threshold 0.5 |
| `lightgbm` | Comparison model. `LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=7, min_child_samples=10, reg_lambda=1.0, random_state=seed, verbose=-1)`, NaN handled natively, threshold 0.5 |

All preprocessing (imputer, scaler, thresholds) is fit **inside** each training fold.
No augmentation in v1. If you add it later, apply it only to training-fold reps.

### Protocol (`train.py`)
1. **CV:** for each `cv_fold` among the train_pool participants, train on the other 7 and predict the held-out one.
   Save out-of-fold predictions with `eval_role="cv_validation"`.
2. **Metrics** (`evaluate.py`), **per participant** then mean ± std across participants:
   balanced accuracy, ROC-AUC (skip when one participant has a single class) and F1 with
   *incorrect* as the positive class. Also report the pooled confusion matrix.
3. **Selection:** rank the 6 (model × feature set) combos by mean CV balanced accuracy, with
   the lower std breaking ties.
4. **Final test:** refit each combo on all train_pool participants and predict every test
   participant **once**, with `eval_role="test"`. Test data is never used in fitting, threshold
   learning or selection. Report test metrics **per `source_dataset`** (label each with its `sensor`):
   - **ui_prmd test:** the full metric set.
   - **Single-class datasets (youtube):** only the specificity on correct reps, i.e. the false-alarm rate (Kinect→MediaPipe domain shift). Never pool these with the ui_prmd numbers.
5. Training data selection: `--train-datasets` (default: every dataset with train_pool participants).
   Add `source_dataset` as a one-hot feature only once two or more datasets are trained on.
6. **Outputs:**
   - `run_id = f"{model_name}-{feature_set}-{timestamp}"`. Use one run_id per combo so the PK `(run_id, recording_id, rep_index)` doesn't collide. Fill `feature_set_version`, `split_version` and `gold_run_id` on every prediction row.
   - Write all predictions to `a2/data/gold/predictions/<timestamp>.parquet` (`REP_PREDICTION_SCHEMA`).
   - Write `a2/models/reports/<timestamp>.json` and `.md`:
     - a comparison table (CV mean ± std per metric, test score per metric) and the selected combo
     - rules thresholds, logreg coefficients and LightGBM feature importances. These are the "why was it flagged" hints in place of mistake labels.
     - the versions used (feature_set, split, baseline, gold_run_id)
     - caveats: 10 healthy subjects, deliberately performed incorrect reps, Kinect rather than MediaPipe, and no evidence the results carry over to older adults
7. CLI: `python -m a2.models.train [--gold-run DIR (default: LATEST)] [--train-datasets ...] [--seed 490]`.

**Done when:** tests check that, in every fold, the training and validation participants are disjoint; that test participants never appear in any fitting call (assert via the indices passed in); that rules thresholds are learned without the validation fold; and that a run on synthetic gold data writes the predictions and report. A real run produces a report with all 6 combos.

---

## Step 7: Docs

- `a2/pipelines/README.md`: add a **Gold layer** section covering the command, inputs and outputs, feature definitions, why `pelvis_rise_m` and `jerk_norm` use hip height above the ankles, split and leakage rules, and the fact that unsegmented data is unused.
- `a2/models/README.md`: install notes (libomp), run commands, how to read the report, and caveats.
- `a2/diagrams/README.md`: add any **new** schema inconsistencies found while building, with the suggested change and why it's useful. This file is for humans.

---

## Adding a new dataset (extension checklist)
1. Write a silver adapter (`adapters/<name>.py`, a `ClinicalDatasetMapper` subclass) that writes `<silver_base>/<dataset_name>/`.
2. Add any new exercise ID spelling to `EXERCISE_ALIASES`.
3. Make sure its metadata yields a `pose_model_version` (or add a branch for it).
4. Run `python -m a2.pipelines.gold`. A new run directory is created, and existing participants keep their split roles.
5. Run `python -m a2.models.train`. If the dataset has both labels, it joins training; otherwise it's evaluated as a held-out check.
No gold or model code should need to change for steps 4–5. If it does, that's a bug.

## Out of scope for v1
- GoldRepSequence and 1D-CNN/GRU models; DTW template matching.
- A `RepMistake` table and per-mistake detectors (they need mistake-type annotations).
- Automatic rep segmentation of the unsegmented recordings.

## Final acceptance checklist
- [ ] `python -m unittest discover -s a2/pipelines/tests -v` passes (old + new tests)
- [ ] `python -m unittest discover -s a2/models/tests -v` passes
- [ ] `python -m a2.pipelines.gold` produces 210 / 13 / 13 rows across ui_prmd + youtube as described above
- [ ] `python -m a2.models.train` writes a predictions Parquet and a report comparing rules_v1, logreg and lightgbm × raw/relative
- [ ] No participant appears in both train_pool and test; test is scored once
- [ ] No zero-filled features; NULLs are documented
- [ ] Gold Parquet columns match `gold_schema.dbml` exactly; DBML not edited without the team
