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
already includes the agreed review changes (`a2/diagrams/README.md` section 1, "Adopted").
Deployment is MediaPipe on laptop webcams, so every feature must be computable from
MediaPipe world landmarks; no Kinect-only features. Don't edit the DBML without the
team. Log any new inconsistency in `a2/diagrams/README.md` (for humans, not instructions).

---

## Ground truth about the silver inputs

| Location | Contents | Use in gold v1 |
|---|---|---|
| `a2/data/sample-clean-data/ui_prmd/` | **Segmented.** 200 recordings = 200 reps (1 rep per recording, `rep_index=0`, frames `[0, frame_count)`), 100 correct and 100 `_inc` (incorrect), 10 participants `ui-prmd:s01..s10`, 44–145 frames at 30 Hz | **Only gold input** |
| `a2/data/clean-new-run/ui_prmd/` | **Unsegmented.** 20 full recordings (639–1310 frames), **0 rep annotations** | Not used. Same reps as above, no labels. Possible later use: checking an automatic rep counter (about 10 reps per recording) |
| `a2/data/sample-clean-data/youtube/` | From `adapters/youtube_pose.py`: 4 clips from 3 videos (`ITv-_BkcrD0` is split into front and side panels), **11 reviewed reps, all `correct=True`**, 3 participants (`youtube:unknown:<video_id>`, grouped by video), 3472 frames, all with `pose_detected=True` after trimming the clips, 33 MediaPipe joints with visibility/presence, real PTS timestamps (~30 fps but not guaranteed), reps are windows inside a clip (`start_frame` > 0), `exercise_id="sit_to_stand"` | **Gold input** (features + baselines). **Not trained on** in v1 because it has only one class; used as an external false-alarm check (Step 6) |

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
   `rep_duration_ms < MIN_DURATION_MS` → `too_short`; a required joint absent in every frame → `missing_joint`;
   `detection_rate < MIN_DETECTION_RATE` → `low_detection_rate` (a missing joint also zeroes the rate, so it is checked first). Unusable reps stay in the table
   with `is_usable=False` and `exclusion_reason` set. Compute what you can for them and leave the rest NULL.
3. Compute signals on usable frames only. Linearly interpolate **short interior gaps (≤ 3 frames)**;
   never extrapolate. Smooth each angle and height signal with
   `scipy.signal.savgol_filter(window=min(7, largest odd ≤ n), polyorder=2)`. If n < 5, don't smooth.
4. `angle(a, b, c)` = degrees between vectors `a−b` and `c−b`, using `arccos(clip(cos, -1, 1))`.

| Feature | Definition |
|---|---|
| `rep_duration_ms` | `end_ms - start_ms` from RepAnnotation |
| `signal_leg` | `both`, or `left` / `right` when the other leg's hip-knee-ankle is present in < 50% of frames (far leg in a side view, G31) |
| knee signal | mean of angle(23,25,27) and angle(24,26,28), or the `signal_leg` side only |
| `knee_angle_min_deg`, `knee_angle_max_deg`, `knee_rom_deg` | min, max, max − min of the smoothed knee signal |
| `knee_peak_velocity_dps` | `max(abs(np.gradient(knee, t_s)))` |
| `knee_peak_velocity_norm` | `knee_peak_velocity_dps × duration_s / knee_rom_deg` (dimensionless); NULL if ROM < 1° |
| `start_posture` | `standing` if the smoothed knee starts above the midpoint of its range, else `seated` (G26) |
| `rise_duration_ms`, `rise_frac` | stand-up phase: deepest bend → following full extension (standing start) or seated minimum → peak extension (seated start); `rise_frac` = rise / duration |
| hip signal | mean of angle(11,23,25) and angle(12,24,26), or the `signal_leg` side only |
| `hip_angle_min_deg`, `hip_angle_max_deg`, `hip_rom_deg` | min, max, max − min |
| `trunk_lean_max_deg` | max angle between `shoulder_mid − hip_mid` and `UP` |
| `pelvis_rise_m` | The hips are the origin every frame, so use the hip height above the ankles: `h = ankle_mid_y` (or the `signal_leg` ankle; positive, y down); `max(h) − min(h)` |
| `knee_asymmetry_mean_deg`, `_max_deg` | mean / max of `abs(left_knee − right_knee)`; NULL unless `signal_leg = both` |
| `jerk_norm` | Dimensionless jerk of smoothed `h(t)`: `log(T^5 / A^2 * ∫ (d³h/dt³)² dt)`, with T = duration in s and A = `pelvis_rise_m`. NULL if A < 1e-3 |
| `knee_rom_ratio_to_baseline`, `rep_duration_ratio_to_baseline`, `knee_rom_pct_of_person_max`, `trunk_lean_delta_deg`, `knee_asymmetry_delta_deg` | filled in Step 4; NULL if there's no baseline |
| `n_frames`, `detection_rate`, `is_usable`, `exclusion_reason` | from steps 1–2 |
| `was_resampled` | true when the rep's frames were resampled to a uniform grid (step 3) |

`trunk_lean_max_deg` is relative to the camera vertical (world axes are camera-aligned, not
gravity-aligned). Webcam tilt adds a constant offset; v1 only documents this, no tilt correction.

Versioning columns:
- `feature_set_version = "fs_v1"`. Stays fixed during the first version; bump it for constant or formula changes after the first release.
- `pose_model_version` comes from silver metadata: `f"{metadata['pose_model_version']}|silver_v{schema_version}"`.
- `gold_run_id = f"gold-{UTC yyyymmddTHHMMSSZ}-{sha256(silver file paths+sizes)[:8]}"`.

Denormalized from Recording: `exercise_id`, `participant_id`, `source_dataset`, `camera_view`.
`sensor` from the silver `sensor` metadata key (required in v3; fail if missing).
From RepAnnotation: `label_correct = correct`, `label_source = label_source`, `label_reviewed = reviewed`.

**Done when:** unit tests pass on synthetic landmarks:
- A straight vertical leg gives a knee angle of 180°, and a 90° bend gives 90° (±0.5°).
- An upright trunk gives lean 0° and a trunk tilted 30° forward gives 30°.
- Dropping joint 11 from every frame gives trunk and hip features NULL, `is_usable=False` and `missing_joint`.
- Dropping joint 25 (or low visibility on 26 and 28) switches to the visible leg: usable, asymmetry NULL.
- `rise_phase` gives the stand-up half for both standing-start and seated-start knee curves.
- A 10-frame rep is marked `too_short`.

---

## Step 4: Baselines and splits

### `GoldRepBaseline` (`build_baselines` in `features.py`)
- `baseline_version="bl_v1"`, `baseline_method="first_n_reps"` (G28).
- Per `(participant_id, exercise_id)`: the first `N_CALIBRATION_REPS = 3` **usable** reps in
  `(recording_id, rep_index)` order. Medians of `knee_rom_deg`, `hip_rom_deg`, `trunk_lean_max_deg`,
  `knee_asymmetry_max_deg` and `rep_duration_ms`, plus the max `knee_rom_deg`. Record `n_reps_used`.
- **No labels used.** This counts as label-free per-person calibration, so computing it for test
  participants is allowed (in deployment it's a short calibration set or a physio-set target).
- Then fill `knee_rom_ratio_to_baseline = knee_rom_deg / knee_rom_ref_deg` and
  `rep_duration_ratio_to_baseline = rep_duration_ms / rep_duration_ref_ms`,
  `knee_rom_pct_of_person_max = 100 × knee_rom_deg / knee_rom_max_ref_deg` and the deltas
  `trunk_lean_delta_deg`, `knee_asymmetry_delta_deg` (rep value − reference) on each rep row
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
- `python -m a2.pipelines.gold` writes **211** feature rows: ui_prmd 200 (100/100) + youtube 11 (all true; the side-view rep comes out `is_usable=False` because the far leg is hidden, see Step 9).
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
- `raw`: `rep_duration_ms, rise_duration_ms, rise_frac, knee_angle_min_deg, knee_angle_max_deg, knee_rom_deg, knee_peak_velocity_dps, hip_angle_min_deg, hip_angle_max_deg, hip_rom_deg, trunk_lean_max_deg, pelvis_rise_m, knee_asymmetry_mean_deg, knee_asymmetry_max_deg, jerk_norm`
- `relative`: `raw` + `knee_rom_ratio_to_baseline, rep_duration_ratio_to_baseline, knee_peak_velocity_norm, knee_rom_pct_of_person_max, trunk_lean_delta_deg, knee_asymmetry_delta_deg`

### Models (`model_name`)
| Name | Definition |
|---|---|
| `rules_v1` (`rules.py`) | Baseline. For each rule feature in `knee_rom_deg, trunk_lean_max_deg, knee_asymmetry_max_deg, rep_duration_ms` (the `relative` set swaps in `knee_rom_ratio_to_baseline` and `rep_duration_ratio_to_baseline`), learn a threshold and direction on the **training fold only** by maximizing balanced accuracy over the candidate midpoints. `predicted_proba_correct` = fraction of rules passed, `predicted_correct` = all rules pass, `threshold = 1.0`. Report the learned thresholds; they serve as a shippable config. |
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
- Automatic rep segmentation of the unsegmented recordings (moved into Phase 2, Step 10).

## Final acceptance checklist
- [ ] `python -m unittest discover -s a2/pipelines/tests -v` passes (old + new tests)
- [ ] `python -m unittest discover -s a2/models/tests -v` passes
- [ ] `python -m a2.pipelines.gold` produces 211 / 13 / 13 rows across ui_prmd + youtube as described above
- [ ] `python -m a2.models.train` writes a predictions Parquet and a report comparing rules_v1, logreg and lightgbm × raw/relative
- [ ] No participant appears in both train_pool and test; test is scored once
- [ ] No zero-filled features; NULLs are documented
- [ ] Gold Parquet columns match `gold_schema.dbml` exactly; DBML not edited without the team

---

# Phase 2: Senior webcam data (Steps 8–15)

Steps 1–7 (gold v1) are built. Phase 2 makes the model useful for the real target:
**older adults on a laptop webcam (MediaPipe)**. Read this whole section before starting.

## Why Phase 2 exists

Median usable-rep features from gold (after the UI-PRMD leg-kinematics fix):

| | UI-PRMD incorrect | UI-PRMD correct | YouTube correct (seniors) |
|---|---|---|---|
| Duration | 3.3 s | 2.75 s | 6.0 s |
| Knee peak velocity | 290 °/s | 285 °/s | 110 °/s |
| Deepest knee angle | 71° | 74° | 94° |
| Trunk lean max | 47° | 27° | 54° |
| Knee asymmetry max | 10° | 5° | 23° |

Correct senior reps look "more incorrect" than UI-PRMD's deliberately incorrect young reps, so
every v1 model flags 100% of them. The two sources differ in population (age, pace), sensor
(Kinect vs monocular MediaPipe) and rep convention. There's no single threshold on raw numbers.
Phase 2 removes the person and pace offsets, fixes the YouTube data issues, and trains on senior
data with synthetic mistakes, using UI-PRMD only to learn *which* features separate good from bad.

**Data target:** 20–30 clean senior sit-to-stand videos. Label each **video** as correct
(reviewed); reps come from automatic segmentation (Step 10), not hand-marked boundaries.

## Ground rules for Phase 2 (in addition to v1's)

- **Schema is adopted.** G25–G31 are in both DBMLs and the pipelines (`a2/diagrams/README.md`
  section 1). Already implemented: `camera_view` (silver + gold), `start_posture` / `rise_*`,
  `signal_leg` (one-leg fallback), the person-normalized features with `first_n_reps` baselines,
  the `auto` / `video_level` values, `target_person` validation, and the `GoldSyntheticRepFeatures`
  schema. The remaining steps are the algorithms: person tracking (8), automatic segmentation (10),
  synthetic generation (12), effect sizes and `rules_v2` (13), one-class models (14), and the
  report. Any further column needs a new proposal; don't add columns the DBML doesn't have.
- **Split by video.** One YouTube video = one participant until a reviewer merges identities.
  The two panels of a split-screen video are the same person, so they share a participant ID and a split.
- **No version bumps yet.** This is still the first version of the project, so keep
  `GOLD_SCHEMA_VERSION="1"`, `feature_set_version="fs_v1"`, `split_version="split_v1"` and the
  current `pose_model_version` strings. Edit the schemas and constants in place. Version bumps
  start after the first release.
- **Re-draw the splits once.** YouTube participants are all `test` today because the data is
  single-class. Once senior videos are trained on, add `--fresh-split` to `python -m a2.pipelines.gold`
  (ignore `LATEST`) and run it once, after the 20–30 senior videos are in. After that, the normal
  carry-forward rule applies again.
- **Synthetic data never scores the model.** Synthetic mistakes are training data only, made
  only from training-fold videos. Headline metrics use real reps only: real senior correct reps
  (false-alarm rate) and real UI-PRMD incorrect reps (detection rate). Synthetic-mistake recall
  can be reported separately, labeled as such.

## Reviewer-provided manifest fields (YouTube)

A person reviews every YouTube clip by hand, so anything a reviewer can see is **supplied in
`a2/data/sample-raw-data/manifests/youtube.json`, not inferred**. Code only checks it. These are the
only Phase 2 proposals that need new raw metadata. G26, G28 and G29 are computed.

| Field (per clip) | Values | Proposal | Required? |
|---|---|---|---|
| `camera_view` | `front` \| `oblique` \| `side` | G25 | yes |
| `target_person` | `{"position": "left"\|"right"\|"center"}` or `{"box": [x0, y0, x1, y1]}` | G30 | when more than one person is visible |
| `roi` | `[left, top, right, bottom]` (normalized; already supported by the adapter) | G30 | split-screen videos, one clip per panel |
| `correct`, `status` | clip-level label and `reviewed` | G27 | yes, once reps are segmented automatically |
| `arm_strategy` | `crossed` \| `free` \| `swing` \| `push_off` | Step 15 | yes (report breakdown only) |
| `participant_id` | the same `youtube:<name>` on clips that show the same person (already supported) | G11 | when known (e.g. both panels of `ITv-_BkcrD0`) |

Example:
```json
{"clip_id": "ITv-_BkcrD0_side", "video_id": "ITv-_BkcrD0", "exercise_id": "sit_to_stand",
 "start_time": "00:00:00", "end_time": "00:00:43", "roi": [0.5, 0.0, 1.0, 1.0],
 "camera_view": "side", "target_person": {"position": "center"}, "arm_strategy": "crossed",
 "participant_id": "youtube:itv-person-1", "correct": true, "status": "reviewed"}
```

**Checks, not replacements.** The adapter estimates the view from the median hip-line yaw over
detected frames (angle of left hip − right hip in the x–z plane of world landmarks: < 25° front,
25–60° oblique, > 60° side). It logs a warning when the estimate disagrees with the reviewer's
`camera_view`. Current data: `-w4DXEG-E7M` 3° (front ✓), `ITv-_BkcrD0_front` 3° (front ✓),
`ITv-_BkcrD0_side` 77° (side ✓), `6ZewaAumizY` 15° (reviewer says `oblique`, so the estimate
says front). That's a borderline "slightly turned" case: lower the front/oblique cut-off to about 12°,
or treat it as a warning to look at, not an error. UI-PRMD has no manifest; its adapter sets `camera_view="front"`
for every recording (measured yaw 0–11°, Kinect facing the subject).

## Step 8: Fix YouTube person selection (silver, `adapters/youtube_pose.py`)

The adapter currently rejects frames with 0 or 2+ detected poses. That's why `ITv-_BkcrD0`
(split-screen side and front view) is only 45% detected and its rep is unusable.

**Who the target person is:** the person who is **seated in the chair at the start of the
clip** and then does the stand-ups. Everyone else is ignored: an instructor demonstrating while
standing, a helper standing next to the chair, people walking through, anyone who stays still.
A senior exercise video often shows an instructor and a participant, and the participant is
the one we want.

1. **Manual hint first** (proposal G30). A clip may set `target_person` in the manifest: `{"position": "left" |
   "right" | "center"}` (where the person sits in the frame at `start_time`) or
   `{"box": [x0, y0, x1, y1]}` in normalized image coordinates. When it's given, use it and skip the
   automatic choice. Reviewers add it whenever more than one person is visible.
2. **Track everyone.** Run MediaPipe with `num_poses` ≥ 3. Link detections across frames into
   tracks by nearest hip midpoint in image coordinates (with a max jump distance).
3. **Automatic choice** (no hint). Keep the tracks that are seated in the first second (smoothed
   knee angle < 120° and hips near knee height in the image). Among those, pick the one with the
   largest knee-angle range over the clip (the person actually standing up). Drop static tracks
   (knee range < 30°).
4. **Ambiguous? Don't guess.** If no track qualifies, or two do within 20% of each other's score,
   write no frames for the clip and log it for review. A wrong person gives confidently wrong
   training data.
5. **Split-screen videos:** treat each panel as its own recording, using a `roi` per clip in the
   manifest. Each panel then has one person. Both panels share the participant ID (same person,
   same split), and each gets its own `camera_view`.
6. Describe the method in metadata `person_selection`.

**Done when:** `ITv-_BkcrD0` reaches ≥ 90% detection in each panel. Synthetic tests with a standing
person plus a seated person who stands up must keep the seated one, both with and without a hint.
An ambiguous case must be skipped and logged.

## Step 9: Camera view

**Goal: one model trained on all views together**, with the view label kept for checking.

Why this can work: features come from MediaPipe **world** landmarks (3D, metres), not 2D image
positions. Knee angle, hip angle and rep timing are joint angles and durations, so they're largely
the same from any view. Trunk lean is measured against the vertical axis, which doesn't change when
the camera moves around the person. What does change by view is **noise**. MediaPipe guesses depth
from a single camera, so:
- From the **front**, forward lean is along the depth axis and comes out noisy and usually too small.
- From the **side**, the far leg is hidden, which makes knee asymmetry noisy.
- **Oblique** (about 45°) is usually the best compromise.

Person normalization (Step 11) helps a lot here. The calibration reps are recorded with the same
camera setup, so a view-specific offset cancels out in the deltas.

1. `camera_view` comes from the reviewer's manifest (see "Reviewer-provided manifest fields"); UI-PRMD
   is always `front`. Proposal G25 carries it into silver and gold. UI-PRMD therefore adds only
   front-view examples, so side and oblique views must come from senior videos.
2. Train one model on all views pooled. Don't add `camera_view` as a feature by default, so the
   model doesn't need to know the view. As an experiment, also train with a `camera_view` one-hot
   and keep it only if it helps clearly.
3. Report every metric **per view** as well as pooled. Keep views roughly balanced in training (aim
   for ≥ 5 videos per view), or weight samples so one view doesn't dominate.
4. **Side view hides the far leg.** Measured on `ITv-_BkcrD0_side`: far knee visibility 0.25 and far
   ankle 0.45 (below `MIN_VISIBILITY`), so the far knee counts as missing in 239/240 frames. The
   two-leg knee signal, and therefore the rep, became unusable. For one-sided visibility, compute the
   knee and hip signals from the **visible leg only** (the one with more frames above
   `MIN_VISIBILITY`), set the asymmetry features to NULL, and don't count the hidden leg against
   `detection_rate`. Record the leg used per rep. This needs a gold schema note before it's
   implemented. **Done (G31):** `signal_leg`; `ITv-_BkcrD0_side` is now usable with the left leg.
5. Optional per-view check: if one view's false-alarm rate is much worse, drop the noisy feature for
   that view rather than training separate models.
6. The app should *suggest* an **oblique** (about 30–45°) laptop position: both legs stay visible and
   forward lean isn't hidden in depth. It shouldn't refuse other angles if the per-view results hold up.

## Step 10: Automatic rep segmentation and a common rep convention

UI-PRMD reps go **standing → seated → standing**. YouTube reps go **seated → standing → seated**
(knee ~100° → ~163° → ~100°). The old `time_to_peak_flexion_frac` measured different phases in
the two datasets (median 0.50 vs 0.14); the phase-invariant `rise_frac` now gives 0.45 vs 0.42.
1. Add `segment_reps(knee_deg, t_s)` in `shared/segmentation.py`: smoothed knee angle and a
   two-threshold state machine with hysteresis (seated < 120°, standing > 150°, with a minimum
   dwell time), or `scipy.signal.find_peaks` on the knee angle with a prominence threshold.
   Output one rep per **stand-up**, from the seated minimum to the next seated minimum. Record
   the thresholds as constants.
2. Silver gets `segmentation = "auto"` and `label_source = "video_level"` (proposal G27). Every
   rep inherits the video's reviewed label.
3. Check the counts by eye on at least 5 videos and the 20 unsegmented UI-PRMD recordings
   (~10 reps each). Counts must match exactly. Record the result in the README.
4. **Done (G26):** `rise_duration_ms`, `rise_frac` and `start_posture` replace the timing feature.
   The argmin/argmax helper is kept for analysis only.

## Step 11: Person-normalized features (the main fix; columns done)

**Done (G28):** the columns below and `first_n_reps` baselines are computed by gold. What's left
is comparing feature sets in the report (end of this step).

Most of the gap is age and pace. Express each rep relative to the same person:
- `knee_peak_velocity_norm` = `knee_peak_velocity_dps × rep_duration_s / knee_rom_deg`
  (dimensionless, so a slow senior and a fast young adult are comparable).
- `knee_rom_pct_of_person_max` = `100 × knee_rom_deg / max(knee_rom_deg over the person's reference reps)`.
- `trunk_lean_delta_deg`, `knee_asymmetry_delta_deg` = the rep value minus the person's median.

**Reference reps** (the person's baseline) must be label-free and defined up front. Use the
first `N_CALIBRATION_REPS = 3` usable reps in time order. In the app, this is the calibration
set done with a physio.

**Trap to avoid:** relative features hide a person who is *consistently* wrong (always leaning
too far), and a UI-PRMD participant's reps are half incorrect. Keep a small set of absolute
features (`trunk_lean_max_deg`, `knee_angle_min_deg`) next to the deltas, and compare
`absolute`, `relative_v2` and `absolute+relative_v2` in the report.

## Step 12: Synthetic mistakes from correct senior reps (`a2/models/augment.py`)

Real senior incorrect reps are scarce. Make them by changing correct ones on purpose.
1. Change the **signals** (knee, hip, lean, height time series), then recompute features with
   the same feature code. Never change feature values directly, because the model would just
   learn the perturbation formula. Refactor `features.py` so features can be computed from
   signals (`features_from_signals`).
2. Mistake types and ranges (to be checked against Step 13's effect sizes):
   - `too_shallow`: scale knee and hip excursion toward standing by 0.55–0.8
   - `too_fast`: time-compress by 0.4–0.65
   - `trunk_lean`: add +15–30° to the lean signal around the deepest bend
   - `asymmetry`: add +10–20° to one knee
3. Mark synthetic reps (`label_source="synthetic"`, `synthetic_mistake=<type>`, proposal G29).
   Generate them only inside the training fold, from that fold's videos. Use a seed and fixed
   counts (for example 2 per type per correct rep).

## Step 13: Use each dataset for what it's good at

> Status 2026-10-23: the training side of this step is built (experiment configs, per-source metrics,
> `train_datasets` vs scored sources, weights, `correct_loo` reference, registry and export; see
> `a2/models/README.md` and `a2/models/experiments/2026-10-23-pooled-training.md`). Effect sizes,
> `rules_v2` and synthetic mistakes are not built yet.

UI-PRMD's young adults performed exercises on purpose, so its raw numbers (speed, depth, lean)
don't describe seniors. But it's still the **only real correct-vs-incorrect data**: the same
person does the movement both right and wrong. That makes it useful in four ways, none of which
needs its absolute values to match seniors:

1. **Which features matter, and in which direction.** Compute per-feature effect sizes on
   person-normalized features (median incorrect − median correct within each person, divided by a
   pooled robust spread). This says, for example, that incorrect reps show more trunk-lean delta and
   less ROM relative to the person's best. Use it to choose the `rules_v2` features and directions.
   Report the table.
2. **How big a mistake is.** Those within-person differences set the ranges for the synthetic
   mistakes in Step 12, so "too shallow" means as shallow as real incorrect reps, not a made-up amount.
3. **A real test of detection.** Held-out UI-PRMD incorrect reps are the only real mistakes we
   have. Every model's detection rate on them is a headline metric. Senior videos only measure
   false alarms.
4. **Extra training data, once normalized.** After Step 11, person-normalized UI-PRMD reps (both
   labels) can be pooled with senior data for training (UI-PRMD test participants excluded). Train
   with and without UI-PRMD and keep it only if the senior false-alarm rate doesn't get worse.

- **Seniors (real correct + synthetic incorrect):** learn the actual `rules_v2` thresholds and
  train logreg on these. That fits the decision boundary to the population that will use the app.
- Leave-one-video-out CV over senior train_pool videos. A final test on held-out senior videos
  (false-alarm rate) plus UI-PRMD test participants (detection and balanced accuracy).

## Step 14: One-class models

Senior data is all correct, which is what an anomaly detector needs. Add to the ladder:
- `person_distance`: robust z-distance of a rep from the person's own reference reps (Step 11).
  Flag above a threshold set on training videos for a target false-alarm rate (for example 10%).
- `isolation_forest`: `IsolationForest(random_state=seed)` fit on training-fold correct senior reps.

Evaluate them exactly like the classifiers (same splits, same headline metrics).

## Step 15: Arm movement (record now, model later)

No gold feature uses elbows or wrists. Shoulders feed trunk lean and hip angle, so arm swing
should have only a small effect. Phase 2 ignores arms, but:
- Add `arm_strategy` notes per clip in the manifest (`crossed`, `free`, `swing`, `push_off`).
- In the report, list the false-alarm rate by `arm_strategy`, so a large effect would show up.
- Pushing off the thighs or chair is a clinically meaningful compensation for seniors and a
  likely future mistake type. Don't treat it as noise.

## Phase 2 acceptance checklist
- [x] Schema proposals G25–G31 adopted in both DBMLs and the pipelines
- [ ] Silver: multi-person videos keep the moving person; split-screen panels separated
- [ ] Auto-segmented counts match hand counts on ≥ 5 videos and the 20 UI-PRMD full recordings
- [ ] Splits re-drawn once with `--fresh-split`; senior videos split by video; split-screen panels share a split
- [ ] Target-person selection follows Step 8 (hint, then seated-at-start rule, else skip and log)
- [ ] Synthetic reps only in training folds; no synthetic rep in any reported headline metric
- [ ] Report compares absolute / relative_v2 / both, rules_v2 / logreg / one-class, with and
      without UI-PRMD in training, pooled and per camera view: false-alarm rate on held-out senior
      videos and detection on real UI-PRMD incorrect reps
