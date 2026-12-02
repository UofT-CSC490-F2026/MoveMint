# Data schema guide

This guide explains MoveMint's two data layers. **Silver** is standard pose data from every
source. **Gold** is one row of measurements per repetition, ready for training and for scoring
app sessions. For each table it covers what the columns mean, why the rules exist, how the
pipelines produce and check the data, and how the next stage uses it. The DBML files are the
spec; this file is the explanation for people.

| File | Read it for |
|---|---|
| [`data-schema.dbml`](data-schema.dbml) | The silver spec: every column, type and rule |
| [`gold_schema.dbml`](gold_schema.dbml) | The gold spec |
| [`exercise_gold_schema.dbml`](exercise_gold_schema.dbml) | Separate gold measurements for balance trials and leg raises; nullable labels, no inferred successful holds |
| [`app_schema.dbml`](app_schema.dbml) | The app's Postgres tables (users, plans, results, sessions index). Generated from `backend/app/models.py` by `python -m backend.app.schema_dbml --write`; a backend test fails when it is stale |
| [`schema-overview.md`](schema-overview.md) | A simplified picture of both layers, for a first look |
| [`pipeline.md`](pipeline.md) | How data flows from raw recordings to a trained model and the app |
| `render.sh` | Regenerates the SVG diagrams from the DBML and Mermaid sources |

Code that implements the schema:

- Arrow schemas and constants: [`shared/schema.py`](../shared/schema.py) (silver),
  [`shared/gold_schema.py`](../shared/gold_schema.py) (gold)
- Checks: [`shared/validation.py`](../shared/validation.py) (silver),
  [`shared/gold_validation.py`](../shared/gold_validation.py) (gold)
- Feature code: [`shared/features.py`](../shared/features.py), splits in
  [`shared/splits.py`](../shared/splits.py)
- Adapters: [`data_pipeline/adapters/`](../adapters/)

Current versions: silver schema **3**, gold schema **1**, feature set **`fs_v1`**. This is still
the project's first version, so schema changes are made in place without bumping a version.

---

## 1. Where silver and gold fit

```
bronze (raw)                  silver                          gold                               models
---------------------------   -----------------------------   --------------------------------   -------------------
UI-PRMD Kinect .txt files  -> recordings.parquet           -> rep_features.parquet            -> train, evaluate,
KINECAL Kinect v2 frames   -> pose_frames.parquet          -> rep_baselines.parquet              register, export
REHAB24 videos + CSV       -> rep_annotations.parquet      -> participant_splits.parquet     -> predictions
YouTube videos + manifest
app session JSON
      (one adapter per source)  (one folder per dataset)      app sessions:
                                                              session_calibrations.parquet
                                                              session_rep_features.parquet
```

Every source becomes **the same three silver tables**, so gold and the models never need
source-specific code. Gold then turns each rep into **one row of numbers**, which is what the
models learn from. Adding a dataset means writing an adapter. If gold or model code has to
change, that's a bug in the contract.

Folder layout:

- Silver: `<silver_base>/<dataset_name>/{recordings,pose_frames,rep_annotations}.parquet`
- Gold: `<gold_base>/<gold_run_id>/{rep_features,rep_baselines,participant_splits}.parquet`,
  plus `<gold_base>/LATEST` naming the newest run
- App-session gold: `<frontend_gold_base>/<frontend_gold_run_id>/{session_calibrations,session_rep_features,rep_baselines}.parquet`

---

## 2. How to read the DBML

- **Parquet tables** (`Recording`, `PoseFrame`, `RepAnnotation`, and every `Gold…` table) are
  the data files.
- **Lookup tables** (`Exercise`, `TargetArea`, `ExerciseTargetArea`, `Joint`) describe reference
  data. Exercise IDs live in `shared/schema.py` and the app's registry (`exercises/*.json`); the
  app's own Postgres tables are in `app_schema.dbml`. Pose data stores only the IDs, so names can
  change without rewriting Parquet.
- **Nested types** (`LandmarkStruct`, `HipOffsetStruct`) are drawn as tables only to show
  their fields. They are stored *inside* `PoseFrame` columns, not as separate files.
- **Silver stubs** in `gold_schema.dbml` (`Recording`, `RepAnnotation`, `PoseFrame`) repeat
  only the columns gold reads, so a silver change that would break gold shows up on the diagram.
- **Enums** (`SplitRole`, `EvalRole`, `CalibrationStatus`, `SyntheticMistake`) are stored as
  plain strings and checked in code.
- **`pk` and `ref`** describe intended keys and relationships. Parquet is just a file format and
  does not enforce them, which is normal for data-lake formats (Parquet, Delta, Iceberg; BigQuery
  and Snowflake don't enforce declared keys either). The pipelines enforce them instead
  (sections 5 and 11): nothing is written unless the checks pass.

---

## 3. How the tables relate

Keys only; the DBML has every column.

```mermaid
erDiagram
  Recording ||--|{ PoseFrame : "frames"
  Recording ||--o{ RepAnnotation : "labelled reps"
  RepAnnotation ||--o| GoldRepFeatures : "measured as"
  GoldParticipantSplit ||--o{ GoldRepFeatures : "role, joined on participant_id"
  GoldRepBaseline ||--o{ GoldRepFeatures : "reference, joined on participant_id"
  GoldRepFeatures ||--o{ GoldRepPrediction : "scored by each model run"
  Recording ||--o| GoldSessionCalibration : "app session setup check"
  Recording ||--o{ GoldSessionRepFeatures : "auto-found app reps"
  GoldRepBaseline ||--o{ GoldSessionRepFeatures : "reference, joined on participant_id"

  Recording {
    string recording_id PK
  }
  PoseFrame {
    string recording_id PK, FK
    int frame_index PK
  }
  RepAnnotation {
    string recording_id PK, FK
    int rep_index PK
  }
  GoldRepFeatures {
    string recording_id PK, FK
    int rep_index PK
    string feature_set_version PK
    string participant_id
  }
  GoldParticipantSplit {
    string participant_id PK
    string split_version PK
  }
  GoldRepBaseline {
    string participant_id PK
    string exercise_id PK
    string baseline_version PK
  }
  GoldRepPrediction {
    string run_id PK
    string recording_id PK, FK
    int rep_index PK
  }
  GoldSessionCalibration {
    string recording_id PK, FK
    string calibration_version PK
  }
  GoldSessionRepFeatures {
    string recording_id PK, FK
    int rep_index PK
    string feature_set_version PK
  }
```

| Join | On | Meaning |
|---|---|---|
| A rep's frames | `PoseFrame` rows of the recording with `start_frame <= frame_index < end_frame` | Half-open boundaries, so back-to-back reps never share a frame |
| `GoldRepFeatures` ↔ `RepAnnotation` | `(recording_id, rep_index)` | Exactly one feature row per labelled rep, per feature-set version |
| `GoldRepFeatures` → `GoldParticipantSplit` | `participant_id` (one `split_version`) | Train/test role, joined in at training time |
| `GoldRepFeatures` → `GoldRepBaseline` | `(participant_id, exercise_id)` + `baseline_version` | Already applied: the relative columns are filled in on each row |
| `GoldRepPrediction` → `GoldRepFeatures` | `(recording_id, rep_index)` | Each prediction also records its feature set, split and gold run |
| `GoldSessionRepFeatures` → `GoldSessionCalibration` | `recording_id` | Each app rep copies its session's calibration status and tilt |

---

# Part A: Silver

## 4. Silver-wide rules (the `Project` note)

| Rule | Why it matters |
|---|---|
| One exercise and one tracked person per recording | Features, baselines and splits are per person. Two people in one recording would mix their data. |
| All pose data uses the 33 MediaPipe joint IDs (0–32) | The app uses MediaPipe, so training data must use the same numbering. Kinect joints are mapped onto these IDs. |
| Partial landmark lists are allowed for other sensors | Kinect measures 12 matching joints. The schema forbids inventing the rest (face, fingers, heels). |
| `Recording`, `PoseFrame` and `RepAnnotation` are separate tables | Most jobs (counting reps, drawing splits, filtering labels) never need frames. Separate tables let them read a few KB instead of every landmark, and labels can be fixed without rewriting pose data. |
| Keys are logical, not enforced by Parquet | See section 2. Enforced by `validation.py`. |
| Account and clinical records stay out of the Parquet files | Keeps personal data out of training files; that lives in the app's Postgres (`app_schema.dbml`). |
| `schema_version` and the required metadata keys are stored in each Parquet file's footer | Provenance travels with the data (section 5). |
| One pose extraction per dataset folder, named by `pose_model_version` | See "Pose extraction" in section 7. |

## 5. Required metadata keys

These are stored **inside each `.parquet` file** as key-value metadata in the file footer, not
in a separate file. Read them with:

```bash
python3 -c "import pyarrow.parquet as pq; print(pq.read_metadata('data/sample-clean-data/youtube/pose_frames.parquet').metadata)"
```

`REQUIRED_METADATA_KEYS` in `shared/schema.py` lists them, and `validate_metadata` rejects a
dataset missing any of them. Adapters may add more.

| Key | Meaning | ui_prmd | youtube | How gold uses it |
|---|---|---|---|---|
| `source_dataset` | Dataset name | `ui_prmd` | `youtube` | Labels rows; splits are drawn per dataset |
| `sensor` | Device or estimator family | `kinect_brekel` | `mediapipe_pose` | Copied to every gold row; results are reported per sensor |
| `pose_model_version` | Exact estimator that produced the landmarks | `kinect_brekel\|ui_prmd22_to_mp12\|fk_v1` | `mediapipe_1.1.1\|model_5134a3aa` | Becomes gold `pose_model_version` (`<value>\|silver_v3`); gold fails if it's missing |
| `landmark_mapping` | How source joints map to MediaPipe IDs | UI-PRMD 22 → MediaPipe 12 | MediaPipe 33 (identity) | Provenance only |
| `world_origin` | Origin of `world_landmarks` | per-frame hip midpoint | per-frame hip midpoint | Confirms features can treat the hips as (0, 0, 0) |
| `timestamp_source` | `source_pts` (real video timestamps) or `derived_fixed_rate` (computed from the frame number) | `derived_fixed_rate` | `source_pts` | Recorded in gold run metadata, next to how many reps were resampled |
| `nominal_fps` | Required when timestamps are derived | `30` | — | Provenance |
| `segmentation` | Where rep boundaries come from (section 7) | `dataset_segmented` | `manual_review` | Gold **skips** datasets with `none` |

Why a fixed set: without it, each source would write its own provenance keys and gold would
need a code branch per source. With it, gold reads the same keys from every dataset.

The table shows the two original sources. KINECAL (`adapters/kinecal.py`, `kinect_v2`
sensor, `assumed_normal` labels) and REHAB24 (`adapters/rehab24.py`, MediaPipe on the dataset's
videos) write the same keys; their commands are in [`data_pipeline/README.md`](../README.md).

YouTube also writes `clip_sources` (each clip's source video, offsets, `target_person`,
`arm_strategy`), `frame_mapping`, `person_selection`, and the model and manifest hashes.

Sample data today:

| Folder | Sensor | Recordings | Frames | Reps | Notes |
|---|---|---|---|---|---|
| `sample-clean-data/ui_prmd` | Kinect | 200 | 18,808 | 200 (100 correct / 100 incorrect) | 1 recording = 1 rep, 10 participants, all front view |
| `sample-clean-data/youtube` | MediaPipe | 18 clips from 5 videos | 6,952 | 25 (17 correct / 8 incorrect) | Reps marked by a reviewer; 5 participants; front, oblique and side views |
| `clean-new-run/ui_prmd` | Kinect | 20 | 20,167 | 0 | Unsegmented (`segmentation = none`); gold skips it |

## 6. Silver tables

### 6.1 `Recording`: one row per recording

| Column | Meaning | ui_prmd | youtube |
|---|---|---|---|
| `recording_id` | Unique ID | from the file name | `youtube:<clip_id>` |
| `exercise_id` | References `Exercise` | `sit_to_stand` | from the manifest |
| `participant_id` | Pseudonymous person ID, prefixed by dataset | `ui-prmd:s01` … | manifest `participant_id`, else `youtube:unknown:<video_id>` |
| `source_dataset` | Dataset name | `ui_prmd` | `youtube` |
| `video_uri` | Source video, only where allowed | null | local file URI |
| `frame_count` | Frames in the recording | Kinect samples | decoded frames in the clip |
| `duration_ms` | Recording length | derived | clip end − clip start |
| `camera_view` | `front`, `oblique` or `side`; null if unknown | always `front` (Kinect faced the subject) | set by the reviewer in the manifest |

**Why `participant_id` matters:** splits are by person, so nobody appears in both training and
test. The dataset prefix stops two datasets' `s01` from being merged. Both panels of a
split-screen video show the same person and share one ID.

**Why `camera_view` matters:** features come from 3D world landmarks, so joint angles are mostly
the same from any angle, but the *noise* differs. From the front, forward trunk lean lies along
the depth axis, which MediaPipe estimates poorly. From the side, the far leg is hidden, so knee
asymmetry is unreliable. The view is stored so results can be reported per view. It is not a
model input by default.

**Who the target person is (video sources):** the person seated at the start of the clip who
then stands up. Today the YouTube adapter keeps a frame only when exactly one pose is detected,
optionally inside a cropped `roi` (`person_selection` records this). A manifest
`target_person` hint is checked but not used yet; tracking several people is planned.

### 6.2 `PoseFrame`: one row per frame

| Column | Meaning |
|---|---|
| `recording_id`, `frame_index` | Primary key. `frame_index` starts at 0 in each recording. A YouTube recording is a clip of a longer video, so the index counts from the start of the **clip**; the offset back to the source video is in metadata `clip_sources` / `frame_mapping`. |
| `timestamp_ms` | Time since the recording started: real decoder timestamps when available (`source_pts`), otherwise `frame × 1000 / fps` (`derived_fixed_rate`). Never decreases. |
| `pose_detected` | False when no single pose was found. The row is still kept. |
| `image_landmarks` | List of `LandmarkStruct`: 2D position in the image (x, y as fractions of width and height) |
| `world_landmarks` | List of `LandmarkStruct`: 3D in metres, MediaPipe axes (x right, y down, z away), centred on the hip midpoint in every frame. **The only landmark column gold uses.** |
| `hip_world_offset` | Where the hip midpoint was *before* re-centring, in metres |

Rules and why:

- **Failed detections keep their row, with null landmarks, never zeros.** A zero joint would
  look like a real joint at the hips, and a missing row would break timing and frame counts.
  `validate_pose_frames` checks that every frame from 0 to `frame_count − 1` exists.
- **A MediaPipe pose has 33 landmarks; other sensors give 1–33.** Missing joints are left out,
  never invented.
- **`joint_id` is unique within each list**, and joints are always looked up by ID, never by
  position in the list.

Which columns are null for which source:

| Column | ui_prmd (Kinect) | youtube (MediaPipe) | Why |
|---|---|---|---|
| `image_landmarks` | **null** | filled | Kinect gives a 3D skeleton; the dataset has no video |
| `world_landmarks` | filled | filled | Both sources provide 3D |
| `hip_world_offset` | filled | **null** | MediaPipe's world landmarks are already hip-centred and don't report the original hip position |
| `visibility`, `presence` | null | filled | Kinect gives no per-joint confidence |
| all landmarks | null if `pose_detected = false` | same | No pose, no landmarks |

**Why `hip_world_offset` exists, and why gold doesn't use it.** Hip-centring removes how far the
pelvis actually rose. Kinect lets us keep that; MediaPipe doesn't. Gold measures `pelvis_rise_m`
as hip height above the ankles instead, which MediaPipe *can* provide, because the app only has
MediaPipe (a Kinect-only feature was declined). The offset's value is as a data check: comparing
it with hip-above-ankle rise exposed a bug in the UI-PRMD leg kinematics.

### 6.3 `LandmarkStruct` (nested type)

| Field | Image list | World list |
|---|---|---|
| `joint_id` | MediaPipe ID 0–32 | same |
| `x`, `y` | fractions of image width and height (can fall outside 0–1) | metres |
| `z` | relative depth, roughly image-x scale | metres |
| `visibility` | 0–1, or null | same |
| `presence` | 0–1, or null | same |

**Visibility** is MediaPipe's confidence, for one joint in one frame, that the joint is actually
visible rather than hidden behind the body or out of view. For example, in a side view the far
knee scores about 0.25 because the near leg hides it.

**"Joint present"** is one rule for all sources: the coordinates are finite numbers **and**
`visibility` is null or at least `MIN_VISIBILITY` (0.5). Null means "this sensor gives no
confidence score" (Kinect), so the joint is trusted. Without this rule, Kinect and MediaPipe
detection rates couldn't be compared.

### 6.4 `HipOffsetStruct` (nested type)

`x`, `y`, `z` in metres, MediaPipe axes, in the sensor's frame. Used only by
`PoseFrame.hip_world_offset`.

### 6.5 `RepAnnotation`: one row per repetition

| Column | Meaning |
|---|---|
| `recording_id`, `rep_index` | Primary key; `rep_index` starts at 0 in each recording |
| `correct` | Whether the rep was done correctly. **This is what the model learns to predict.** Never null. |
| `start_frame`, `end_frame` | Boundaries as `PoseFrame.frame_index` values. Start is included and end is excluded, so `30, 120` means frames 30–119. |
| `start_ms`, `end_ms` | The same boundaries in milliseconds |
| `label_source` | Where `correct` came from: `dataset`, `manual_review`, `video_level`, or `assumed_normal` (KINECAL: no form label, treated as correct because of the cohort) |
| `reviewed` | Whether a person confirmed the label. Required for `manual_review` and `video_level`; null for `dataset` and `assumed_normal`. |

Checked on write: `0 <= start < end <= frame_count` (and the same in ms), unique keys, allowed
`label_source` values, and `reviewed` present where required.

**Why `label_source` and `reviewed`:** gold copies them onto every row, so a model can be trained
or evaluated on trusted labels only.

| Dataset | `label_source` | `reviewed` | `correct` |
|---|---|---|---|
| ui_prmd | `dataset` | null | 100 true, 100 false |
| youtube | `manual_review` | true | 17 true, 8 false |
| kinecal | `assumed_normal` | null | all true |

Lookup tables: `Exercise` holds stable snake_case IDs such as `sit_to_stand`, and adapters must
use the exact IDs in `EXERCISE_IDS`. (UI-PRMD once wrote `sit-to-stand`, which would silently drop
a whole dataset from a join; gold still maps old spellings through `EXERCISE_ALIASES`.) `Joint`
holds the 33 MediaPipe names (`11 = left_shoulder`, `25 = left_knee`, …). `TargetArea` and
`ExerciseTargetArea` describe which body areas an exercise targets and aren't used yet.

## 7. Silver concepts

### Pose extraction

The "model" here is the **pose estimator** (a MediaPipe version and model file, or Kinect with
Brekel software), not a classifier. An extraction is one run of the estimator over the source
videos; its output is the `pose_frames` table. Each dataset folder holds exactly one extraction.
Re-running with a different estimator gives slightly different landmarks for the same frames, so
it goes in a **new folder** with a new `pose_model_version`. If two extractions shared a folder,
two rows would share a `(recording_id, frame_index)` key with no way to tell them apart, and a
change in model accuracy could come from the estimator rather than the classifier.

The same estimator can also give slightly different output on different processors. Running
YouTube extraction on a Mac (arm64) and on AWS Fargate (amd64) gave landmarks a few millimetres
apart (median 4 mm on the key joints). Build a dataset on one platform; the AWS workflow is the
reference.

### Segmentation (where rep boundaries come from)

| `segmentation` | Boundaries come from | Used by |
|---|---|---|
| `dataset_segmented` | The dataset ships reps already split | UI-PRMD (one file per rep) |
| `manual_review` | A reviewer marks each rep in the manifest | YouTube |
| `auto` | Code finds reps from the knee angle | Planned for training videos |
| `none` | No boundaries | Unsegmented UI-PRMD and app sessions; **training gold skips it** |

Automatic segmentation already runs on app sessions (`shared/segmentation.py`). It is plain
code, not a trained model: the smoothed knee angle below 120° counts as seated and above 150° as
standing, with a minimum time in each state. The gap between the two thresholds stops a wobble
from counting as extra reps. Each stand-up is one rep. Once it runs on training videos, the
reviewer labels a whole clip once and every rep inherits that label (`label_source = video_level`).

### What counts as one rep

| Source | One rep | Why |
|---|---|---|
| UI-PRMD | stand → sit → stand | How the dataset was recorded |
| YouTube and app | sit → stand → sit | How senior videos start and end, and what the segmenter produces |

Gold handles both: it records `start_posture` per rep and measures the stand-up phase
(`rise_duration_ms`, `rise_frac`) the same way either way. New manifests should use
sit → stand → sit.

### Joint present and detection rate

Three levels, from smallest to largest:

1. **Visibility**: one joint, one frame. MediaPipe's 0–1 confidence (section 6.3).
2. **Joint present**: one joint, one frame. Finite coordinates and visibility null or ≥ 0.5.
3. **Detection rate**: one rep, computed in gold. A frame is *usable* when a pose was detected
   **and** all 8 required joints are present (shoulders 11/12, hips 23/24, knees 25/26, ankles
   27/28). `detection_rate = usable frames / frames in the rep`. Below 0.9 the rep is kept but
   marked unusable. In a side view gold uses only the visible leg (`signal_leg`), so the hidden
   leg doesn't count against the rate.

### Why so many nullable columns

Nulls here record "this source can't measure this", which is information. The alternatives are
worse:

- **A schema per source:** gold would need a code path per source.
- **Fake values (zeros):** models would learn from invented data.
- **Dropping the columns:** loses MediaPipe visibility (needed for the side-view fallback) and
  the Kinect hip offset (which caught the kinematics bug).

They're also cheap: Parquet stores nulls as a bitmap, about 1 bit per row.

## 8. How the pipelines make silver match the schema

Each adapter subclasses `ClinicalDatasetMapper` (`shared/dataset_mapper.py`) and implements
`map_recordings`, `map_pose_frames`, `map_rep_annotations` and `parquet_metadata`. The shared
`map()` then:

1. Runs `validate_dataset` on every row: types and nullability, unique keys, every frame and rep
   pointing to an existing recording, no missing frames, non-decreasing timestamps, rep boundaries
   inside the recording, allowed `exercise_id`, `label_source` and `camera_view` values, landmark
   IDs 0–32 and unique, visibility and presence in 0–1, and null landmarks when `pose_detected` is
   false.
2. Runs `validate_metadata`: every required key present, allowed `timestamp_source` and
   `segmentation` values, `nominal_fps` when timestamps are derived.
3. Builds the tables with the fixed Arrow schemas and attaches the metadata to the file footer.
4. Writes with zstd and refuses to overwrite existing files. If any check fails, nothing is written.

| Requirement | UI-PRMD (`adapters/ui_prmd.py`) | YouTube (`adapters/youtube_pose.py`) | App (`adapters/frontend.py`) |
|---|---|---|---|
| One person per recording | One subject per file | Frames with exactly one detected pose, optionally inside `roi` | Frames where the browser found exactly one pose |
| Joints, axes, units | Kinect joints → 12 MediaPipe IDs by forward kinematics; cm → m; axes flipped to MediaPipe | Already MediaPipe | Already MediaPipe |
| Timestamps | Derived from 30 Hz | Real decoder timestamps | The browser's frame times |
| `camera_view` | Always `front` | From the manifest | From the app, or null |
| Rep boundaries and labels | Segmented files; `correct = false` when the file name ends in `_inc` | Manifest times converted to clip-local frames | None (`segmentation = none`); gold finds reps itself |

**What the checks don't catch.** Schema checks confirm the *shape*, not that values are
believable. The UI-PRMD kinematics bug (ankles above the hips while seated) passed every schema
check and was found by comparing hip-above-ankle rise with `hip_world_offset`. When adding a
source, plot a few frames and check that standing knees are near 180° and ankles are below the hips.

---

# Part B: Gold

## 9. Gold-wide rules (the `Project` note)

| Rule | Why it matters |
|---|---|
| One row per repetition; one rep = one training example | The app's feedback is per rep, and the tabular models (logistic regression, boosted trees) need one fixed-length row per example |
| Target: binary `correct` vs `incorrect`, sit-to-stand only | The data has no mistake-type labels yet, so there are no per-mistake columns. Shoulder abduction and side leg raise have their own gold (`exercise_gold.py`, [`exercise_gold_schema.dbml`](exercise_gold_schema.dbml)) |
| Splits are by participant, in one table, never on rep rows | Keeps each person on one side of train/test, and a rep's role changes between cross-validation folds (section 10.3) |
| Every feature must be computable from MediaPipe world landmarks | The app only has MediaPipe; a Kinect-only feature could never be used in production |
| Only the 12 joints common to all sources (11–16, 23–28), selected by `joint_id` | No feature can depend on a joint one source lacks |
| Time comes from `PoseFrame.timestamp_ms`, never an assumed frame rate | Video and app frame rates vary; uneven gaps are resampled to a uniform grid first |
| Missing joints make dependent features NULL, never zero | Same reason as silver: zero is a real value |
| Datasets with `segmentation = none` are skipped and listed in the run metadata | It's visible why a dataset contributed no rows |
| One model is trained on all camera views pooled; `camera_view` is kept for reporting | Not enough data per view for separate models; per-view results show where it breaks |
| Synthetic reps and app sessions get their own tables | An artificial or unlabeled rep can never be mistaken for a real labelled one |
| Every row carries version columns | Any model result can be traced to the exact features, pose estimator and run (section 11) |

Run metadata (in each gold file's footer): `gold_run_id`, `silver_input`, `gold_schema_version`,
`feature_set_version`, per-dataset details in `datasets` (pose model, sensor, silver schema
version, `timestamp_source`, rep and resampled counts), `skipped_datasets` with the reason, and
every feature constant (`feature_required_joints`, `feature_min_duration_ms`,
`feature_min_detection_rate`, `feature_savgol`, …).

## 10. Gold tables

### 10.1 `GoldRepFeatures`: one row per labelled rep (the training table)

Key: `(recording_id, rep_index, feature_set_version)`. Angles are in degrees, lengths in metres.

| Group | Columns | Meaning |
|---|---|---|
| Identity | `recording_id`, `rep_index`, `exercise_id`, `participant_id`, `source_dataset`, `sensor`, `camera_view` | Copied from silver, so models never re-read silver. `participant_id` is the join key to splits and baselines. |
| Label | `label_correct`, `label_source`, `label_reviewed` | Copied from `RepAnnotation`; `label_correct` is the target |
| Timing | `rep_duration_ms`, `start_posture`, `rise_duration_ms`, `rise_frac` | Rep length; whether it starts seated or standing; the stand-up phase and its share of the rep |
| Leg used | `signal_leg` | `both`, or `left`/`right` when the other leg is visible in fewer than half the frames |
| Knee | `knee_angle_min_deg`, `knee_angle_max_deg`, `knee_rom_deg`, `knee_peak_velocity_dps`, `knee_peak_velocity_norm` | Hip–knee–ankle angle: deepest bend, fullest extension, range of motion, peak speed, and speed scaled by duration and range |
| Hip and trunk | `hip_angle_min_deg`, `hip_angle_max_deg`, `hip_rom_deg`, `trunk_lean_max_deg`, `pelvis_rise_m` | Shoulder–hip–knee angle and range; peak forward lean from vertical; how far the hips rise above the ankles |
| Symmetry | `knee_asymmetry_mean_deg`, `knee_asymmetry_max_deg` | Left-minus-right knee angle; NULL unless both legs are visible |
| Smoothness | `jerk_norm` | Dimensionless jerk of the hip-height curve; higher is less smooth |
| Person-relative | `knee_rom_ratio_to_baseline`, `rep_duration_ratio_to_baseline`, `knee_rom_pct_of_person_max`, `trunk_lean_delta_deg`, `knee_asymmetry_delta_deg` | The same measurements compared with the person's baseline (10.2); NULL without one |
| Quality | `n_frames`, `detection_rate`, `is_usable`, `exclusion_reason`, `was_resampled` | Whether the rep is trustworthy, and why not |
| Versions | `feature_set_version`, `pose_model_version`, `gold_run_id` | Section 11 |

How a row is computed (`compute_rep_features`):

1. Take the rep's frames (`start_frame <= frame_index < end_frame`) and build an array of the
   world landmarks, with NaN wherever a joint is missing or below the visibility cut-off.
2. Choose the signal leg, then mark each frame *usable* when a pose was detected and every
   required joint is present (both shoulders and hips, plus the knee and ankle of each signal leg).
3. Apply the quality rules, in this order: shorter than 500 ms → `too_short`; a required joint
   absent in every frame → `missing_joint`; detection rate below 0.9 → `low_detection_rate`.
   An unusable rep **stays in the table** with `is_usable = false` and whatever could be computed.
4. Fill short interior gaps (up to 3 frames) by interpolation, never extrapolating. If frame
   intervals vary by more than 20% of the median, resample to a uniform grid (`was_resampled`).
5. Smooth each angle and height signal (Savitzky–Golay, window 7, order 2), then compute the
   features from the smoothed signals, with speeds from the real timestamps.

Why some features are defined the way they are:

- **`pelvis_rise_m` and `jerk_norm` use hip height above the ankles.** World landmarks are
  re-centred on the hips in every frame, so the hips never appear to move. The ankles' height
  below the hips gives the same rise, and every source can compute it.
- **`trunk_lean_max_deg` is measured against the camera's vertical.** World axes follow the camera,
  not gravity, so a tilted webcam adds a constant offset. The baseline delta
  (`trunk_lean_delta_deg`) cancels it; app sessions also correct it directly (10.5).
- **`signal_leg`.** In a pure side view MediaPipe can't see the far leg (in one sample clip the far
  knee was missing in 239 of 240 frames). Using the visible leg keeps those reps usable; asymmetry
  is NULL because only one leg was measured.
- **`rise_duration_ms` and `rise_frac`.** UI-PRMD reps start standing and YouTube reps start seated,
  so "time to the deepest bend" would measure different phases. The stand-up phase means the same
  thing in both.
- **`knee_peak_velocity_norm`.** Older adults move more slowly through a smaller range. Scaling peak
  speed by duration and range makes a slow senior and a fast young adult comparable.

A gold run from UI-PRMD and YouTube alone has 225 rows. UI-PRMD contributes 200 reps (100 correct,
all usable). YouTube contributes 25 reps (17 correct, 20 usable; 5 excluded for `low_detection_rate`).
7 reps use one leg. Runs that also include KINECAL, like the one behind kinecal-v4, add its reps.

### 10.2 `GoldRepBaseline`: one row per person and exercise

Key: `(participant_id, exercise_id, baseline_version)`.

| Column | Meaning |
|---|---|
| `baseline_version`, `baseline_method` | `bl_v1`, `first_n_reps`: the person's first 3 usable reps in recording and rep order |
| `n_reps_used` | How many reps contributed (fewer than 3 if the person has fewer usable reps) |
| `knee_rom_ref_deg`, `hip_rom_ref_deg`, `trunk_lean_ref_deg`, `knee_asymmetry_ref_deg`, `rep_duration_ref_ms` | Medians over the reference reps |
| `knee_rom_max_ref_deg` | The person's deepest reference rep |

**Why baselines exist:** older adults move more slowly and less deeply than the young adults in
UI-PRMD, so raw angles and speeds don't transfer between the groups. Comparing each rep with the
person's own normal removes that gap.

**Why they never use labels:** gold has to work for unlabelled data too. In the app, the form
model's references are a baseline session that a clinician recorded with the patient and approved
(`backend/app/baselines.py`); free accounts without a clinician get heuristic coaching only. Because the baseline is
label-free, it is fine to compute it for test participants too.

**Two caveats.** Relative features hide a person who is *always* wrong, so the absolute values stay
in the table. And UI-PRMD's "first 3" reps can include deliberately incorrect ones, so training
builds its own reference instead: the person's correct reps, chosen by label, standing in for the
clinician-approved baseline the app records (`form-analysis-model`). That reference is computed
during training, not stored in gold.

### 10.3 `GoldParticipantSplit`: one row per person

Key: `(participant_id, split_version)`.

| Column | Meaning |
|---|---|
| `source_dataset` | Splits are assigned within each dataset |
| `split_version` | `split_v1` |
| `split_role` | `train_pool` (training and cross-validation) or `test` (held out until the final evaluation) |
| `cv_fold` | One fold per `train_pool` person (leave-one-person-out); NULL for `test` |
| `seed`, `created_at` | Seed 490 makes the draw reproducible; `created_at` is UTC |

How roles are assigned (`assign_splits`):

- Within each dataset with both labels, the IDs are sorted and 2 people are drawn into `test`
  with the seed. Everyone else goes to `train_pool`.
- A dataset with only one label class puts everyone in `test`. A classifier can't learn from one
  class, so such a dataset measures false alarms instead.
- **Roles are stable.** When new data arrives, existing people keep their role and fold, and only
  new people are assigned. Changing someone's role needs a new `split_version`, so earlier test
  results stay honest.

**Why splits aren't columns on the rep rows:** in leave-one-person-out cross-validation, a rep is
training data in most folds and validation data in one. No single column could hold that, so
training joins the split in on `participant_id`.

**Why participant IDs carry their dataset** (`ui-prmd:`, `youtube:`, `frontend:`): two datasets'
people can never be merged by accident. A web video counts as one person until a reviewer confirms
otherwise.

### 10.4 `GoldRepPrediction`: one row per rep per model run

Key: `(run_id, recording_id, rep_index)`.

| Column | Meaning |
|---|---|
| `run_id` | One model and feature set per run, such as `logreg-relative_only-<timestamp>` |
| `model_name` | `rules_v1`, `logreg`, `lightgbm` or `person_distance` |
| `eval_role` | `cv_validation` (predicted while the person was held out) or `test` (final evaluation) |
| `cv_fold` | The fold for CV predictions; NULL for test |
| `predicted_proba_correct`, `predicted_correct`, `threshold` | The score, the decision, and the cut-off used |
| `feature_set_version`, `split_version`, `gold_run_id` | Exactly which inputs produced the prediction |

**Why predictions are stored per rep:** metrics are computed **per person** and then averaged, with
a spread, rather than as one pooled number. With only a few people, one person's result can move
the pooled figure a lot.

### 10.5 `GoldSessionCalibration`: one row per app session

Key: `(recording_id, calibration_version)`.

The app asks the user to stand still for about 3 seconds. This table records what that window
showed and the tilt correction applied to the session.

| Check, in order | Fails when | `calibration_status` |
|---|---|---|
| A calibration window was sent | the app sent none | `no_calibration` |
| Enough frames | fewer than 15 frames in the window | `too_few_frames` |
| Joints visible | fewer than 90% of frames have every required joint present | `joints_not_visible` |
| In frame | fewer than 90% of frames have every required joint inside the image | `out_of_frame` |
| Still | shoulder or ankle positions spread more than 5 cm | `not_still` |
| Standing | median knee angle below 140° | `not_standing` |
| Camera tilt | tilt above 30° | `tilt_too_large` |

When all checks pass (`ok`), the measured "up" direction (ankles to shoulders) defines a rotation
that turns camera axes into gravity axes, and it is applied to the world landmarks before features
are computed. A failed check leaves the rotation at identity and is reported, so the app can ask the
user to adjust the camera. The table also stores segment lengths, the standing knee angle (which
lowers the segmenter's "standing" threshold for people who can't fully straighten their knees), and
how many single-frame tracker flips were rejected.

### 10.6 `GoldSessionRepFeatures`: one row per automatically found app rep

Key: `(recording_id, rep_index, feature_set_version)`.

Every feature column has **the same name, type and formula** as `GoldRepFeatures` (both use
`compute_rep_features`), so a model trained on `GoldRepFeatures` reads this table unchanged.
The differences:

- **No label columns.** App sessions are unlabeled; the label is what the model supplies.
- **Rep boundaries on the row** (`start_frame`, `end_frame`, `start_ms`, `end_ms`), because silver
  `RepAnnotation` requires a label. `segmentation_method` records the segmenter
  (`auto_knee_hysteresis_v1`).
- **Calibration copied in** (`calibration_status`, `camera_tilt_deg`). Trunk lean and pelvis rise
  are measured after tilt correction when calibration passed.
- Person-relative columns use `GoldRepBaseline` rows for `frontend:` participants: their first 3
  usable reps across sessions. This is separate from the app's form model, whose reference reps
  come from the clinician-approved baseline session (`backend/app/baselines.py`).

Training never reads this table, and training gold skips app silver (`segmentation = none`).

### 10.7 Synthetic and optional tables

- **`GoldSyntheticRepFeatures`:** practice mistakes made from correct train-pool reps by moving
  their 3D body points (too shallow, trunk lean, asymmetry, stance, arm position) and re-measuring
  with the same code (`data_pipeline/synthetic.py`). Training-only: never in `GoldRepFeatures` or a
  reported real-data metric. Results: [docs/experiments](../../docs/experiments/).
- **`GoldRepSequence` (optional):** each rep as a fixed-length series of angles, for future sequence
  models (1D-CNN, GRU). Same key and split rules as `GoldRepFeatures`.

## 11. Versions and provenance

| Column | Current value | Records | Bump when (after the first release) |
|---|---|---|---|
| `feature_set_version` | `fs_v1` | Feature definitions and smoothing settings | A formula or constant changes |
| `pose_model_version` | e.g. `mediapipe_1.1.1\|model_5134a3aa\|silver_v3` | Pose estimator and silver schema version | Set automatically from silver |
| `gold_run_id` | `gold-<UTC time>-<hash of the silver inputs>` | The run that wrote the row | Every run |
| `baseline_version` | `bl_v1` | Baseline method and parameters | The method changes |
| `split_version` | `split_v1` | The participant split | A role must change |
| `calibration_version` | `cal_v1` | Calibration rules and thresholds | A check or threshold changes |

Each gold run writes to its own `<gold_run_id>/` folder, refuses to overwrite existing files, and
updates `LATEST` only after success. By default a new run carries the split roles forward from
`LATEST`.

## 12. How the pipelines make gold match the schema

`data_pipeline/gold.py` reads every dataset folder under the silver base (or those given with
`--datasets`), skipping datasets with no rep annotations or `segmentation = none`. Before writing,
`gold_validation.py` checks:

- Every column against the Arrow schema: no unexpected fields, no nulls in required columns,
  every float finite.
- Primary keys unique in every table, and `cv_fold` unique (one person per fold).
- **Exactly one feature row per silver rep**, with `label_correct`, `label_source` and
  `label_reviewed` equal to the silver values.
- Every participant in the feature table has exactly one split row and one role.
- Value rules: `detection_rate` and `rise_frac` in 0–1; allowed values for `signal_leg`,
  `start_posture`, `split_role` and `exclusion_reason`; `exclusion_reason` set exactly when
  `is_usable` is false; asymmetry NULL for one-leg reps; `cv_fold` set only for `train_pool`.
- App tables: boundaries inside their recording, allowed `calibration_status` values, and a valid
  3×3 rotation.

If any check fails, the run writes nothing.

## 13. How the models use gold

Training ([`form-analysis-model`](../../form-analysis-model/README.md), locally or in the cloud
workflow) reads `rep_features`, `participant_splits` and the movement sidecar from a gold run, joins
them on `participant_id`, and keeps only `is_usable` rows. The app's sit-to-stand model
(`kinecal-v4`) is a logistic regression on five form features plus two comparisons with the
person's reference reps (stance width and arm position), with synthetic faults at 30% of the
incorrect class's weight.

Models are compared with leave-one-person-out cross-validation on `train_pool` people, then tested
once on the `test` people. Every report names its gold run, so each number traces back to its inputs.
The A2 model ladder (rules, logistic regression, LightGBM over `raw` / `relative` / `relative_only`
feature sets) is kept in tag `a2-final`.

---

## 14. Design trade-offs and next steps

### Two steps run only on app data

Training and app tables share feature columns; tilt correction and automatic rep boundaries run only
on app sessions. Each rep is also compared with the person's own references, which cancels a constant camera
tilt. Next step: run both steps on training data too.

| Difference | Affects | Next step |
|---|---|---|
| **Tilt correction.** App sessions are rotated so "up" is gravity. UI-PRMD and YouTube use camera axes, so their lean includes each camera's tilt (the demo sessions measured 15–17°). | `trunk_lean_max_deg`, `pelvis_rise_m` and their baseline deltas | Estimate tilt for training recordings from their standing frames and apply the same rotation, or switch tilt correction off for app data until then |
| **Rep boundaries.** Training reps come from the dataset or a reviewer and include some hold time. App reps are found automatically, edge to edge, so they exclude holds. | `rep_duration_ms`, `rise_frac`, `jerk_norm`, `knee_peak_velocity_norm`, `rep_duration_ratio_to_baseline` | Run the same segmenter on the training recordings, check the counts against the hand counts, and compare the feature distributions |

The flipped-frame filter also runs only on app data, but that isn't a mismatch: YouTube training
data has no such frames.

### Data choices

- **UI-PRMD** (10 healthy adults performing mistakes on purpose) supplies the real labelled
  mistakes; KINECAL older adults set normal ranges and false-alarm checks; synthetic faults add
  mistakes UI-PRMD lacks. Together they cover what no single dataset does.
- **Small cohorts:** with about 9 people in cross-validation, one person moves balanced accuracy by
  about 0.05. That is why results are reported per person, the gate tolerance is 0.05, and the
  simpler logistic model is preferred when models tie.
- YouTube `camera_view` comes from the reviewer's manifest (`data-schema.dbml` notes a yaw check as a
  next step); `RepAnnotation` boundaries are clip-local `PoseFrame.frame_index` values.

## 15. Adding a new dataset

1. Write `adapters/<name>.py` subclassing `ClinicalDatasetMapper`.
2. Guarantee one person per recording, map joints to MediaPipe IDs, convert to metres and MediaPipe
   axes, and centre on the hip midpoint.
3. Use real timestamps where possible; otherwise `derived_fixed_rate` plus `nominal_fps`.
4. Return every required metadata key, with a `pose_model_version` that names the estimator.
5. Prefix `participant_id` with the dataset name.
6. Set `camera_view`, `segmentation` and `label_source` honestly; use `none` if there are no rep
   boundaries.
7. Plot a few frames as a sanity check (section 8).
8. Run gold, then training. Existing people keep their split roles, and no gold or model code should
   need to change.

## 16. Changing the schema

1. Propose the change to the team with the reason. A column nobody reads is cost without benefit.
2. Update the DBML, the Arrow schema (`shared/schema.py` or `shared/gold_schema.py`), the validators
   and the tests in the same change.
3. Regenerate the diagrams with `./render.sh`.
