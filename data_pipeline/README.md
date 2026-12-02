# Data pipelines

Runnable entry points live at the top level. Shared code and source adapters
are implementation modules, not additional commands:

```text
data_pipeline/
  clinical.py           # clean UI-PRMD at a supplied path (m05 sit-to-stand, m06, m07)
  kinecal.py            # download/clean KINECAL sit-to-stand and balance trials
  rehab24.py            # REHAB24-6 Ex1/Ex4 videos -> silver (shoulder abduction, side leg raise)
  youtube.py            # download YouTube videos and source metadata
  youtube_pose.py       # extract MediaPipe poses from annotated raw videos
  gold.py               # sit-to-stand silver -> gold features and frozen participant splits
  exercise_gold.py      # gold measurements for the other exercises (exercise_v5)
  synthetic.py          # synthetic faulty reps (+ synthetic_arm.py, synthetic_leg.py); training only
  frontend.py           # app webcam sessions: landing JSON -> silver -> inference gold
  session_cache.py      # per-recording measurement cache for the API's session processing
  session_summary.py    # per-session summary the API returns
  fall_videos.py        # UR Fall videos -> app-format poses for frontend/scripts/fall-replay.js
  adapters/             # one per source: ui_prmd, kinecal, rehab24, youtube_pose, frontend
  shared/               # schemas, validation, mapper/writer, coordinates, calibration, segmentation,
                        # features (sit-to-stand, arm, leg, movement), splits, rep screening, config
  manifests/youtube.json  # curated, reviewed YouTube clips and reps
  tests/
  demo/                 # earlier capture prototype (see demo/README.md)
  diagrams/             # silver, gold, exercise-gold and app DBML specs, and their guide
  envs/                 # .env.configs.local: local settings (.env.configs.dev is an empty placeholder)
```

## Design decisions

| Decision | Why |
|---|---|
| Bronze → silver → gold; every source becomes the same three silver tables | Gold and models need no source-specific code; a new dataset is one adapter |
| MediaPipe's 33 joint IDs, metres, hip-centred world coordinates | The app runs MediaPipe, so training data is in the format it sees |
| Never zero-fill; missing joints make dependent features NULL | A zero is a real position and would teach the model invented data |
| Splits by participant, seeded, carried forward between runs | No person in both train and test; earlier test results stay valid |
| Label-free personal baselines (first 3 usable reps) | Older adults move differently from the young adults in UI-PRMD; comparing with the person's own normal closes that gap |
| Writes refuse to overwrite; provenance in each Parquet footer | Every model result traces back to exact inputs |
| `assumed_normal` labels for KINECAL, never ground truth | Cohort data sets normal ranges and false-alarm checks, not "incorrect" examples |
| Separate exercise gold (`exercise_gold.py`) for non-sit-to-stand exercises | Each exercise keeps its own features while sharing the split rule ([decision](../docs/cloud-pipeline-decisions.md)) |
| App sessions get their own inference tables, same feature code | An unlabelled rep can never be mistaken for a labelled one, yet the model reads it unchanged |

The schema guide with the reasoning per table is [diagrams/README.md](diagrams/README.md).

Conventions:

- Run from the repository root as modules: `python -m data_pipeline.<name>`.
- Storage goes through `resolve_filesystem()` (`shared/dataset_mapper.py`), so local paths and
  `s3://` URIs use the same code.
- Writes use zstd Parquet and refuse to overwrite existing files.
- Settings: CLI > process environment > `envs/.env.configs.local`; relative paths resolve from the
  repository root.
- Validation raises `ValueError("<path>: <message>")`; CLIs log the error and exit 1.
- Never zero-fill: a missing joint makes the features that need it NULL.
- Tests: `python -m pytest data_pipeline/tests -q` (as in CI).

The A2 build guide these came from is `a2-final:a2/CLAUDE.md`.

The old `data_pipeline.run` command is now `data_pipeline.clinical`. Python imports
also moved to `shared` and `adapters`; examples below use the new locations.

For processing and verification on AWS, use the infrastructure's
[manifest-driven workflow](../infra/WORKFLOW.md). It calls these same pipeline
modules and records the accepted attempt after verification.

## Getting the data

Datasets are not in git (`data/` is ignored). Download what you need from the source
into the default paths, or point the commands at another folder:

| Data | Source | Default local path |
|---|---|---|
| UI-PRMD Kinect segmented (correct + incorrect) | [UI-PRMD dataset page](https://www.idahofallshighered.org/vakanski/ui-prmd.html) | `data/sample-raw-data/UI-PRMD/Segmented/Kinect/{Positions,Angles}` |
| KINECAL | `python -m data_pipeline.kinecal download` (PhysioNet) | `data/sample-raw-data/kinecal` |
| REHAB24-6 | [Zenodo 13305826](https://zenodo.org/records/13305826) | `data/sample-raw-data/REHAB24` |
| YouTube clips | `python -m data_pipeline.youtube --manifest data_pipeline/manifests/youtube.json` | `data/sample-raw-data/youtube` |

Why each dataset is here (what it gives the app that the others don't):

| Data | What it gives MoveMint | Limit we work around |
|---|---|---|
| UI-PRMD sit-to-stand (`m05`) | The only labelled correct **and** incorrect sit-to-stands: the binary label the form classifier trains on | Healthy adults performing the errors on purpose, Kinect joints (mapped to MediaPipe's) |
| KINECAL | The target population: older adults' five-times sit-to-stand, with participant groups including fall history (`--groups FHs FHm`), and eyes-open balance trials for the balance gold | No form labels: reps are `assumed_normal` (a cohort assumption, never reviewed), so they set normal ranges and baselines, not "incorrect" examples |
| REHAB24-6 (Ex1, Ex4) | Shoulder abduction and side leg raise, the plan's other exercises, filmed from front, half-profile and side: we run MediaPipe on the video, exactly as the app does | Only the original 30 FPS Ex1/Ex4 videos are used; reps come from the dataset's own annotations, not our segmentation |
| YouTube clips | Real homes, cameras and lighting through the app's own pose model: the domain shift test | Few people (5 videos); reps are reviewed and labelled by hand in the manifest, and AI-generated videos are never used for synthetic faults |
| App sessions (`data/frontend`) | What the deployed model actually sees | Unlabelled: inference input only ([synthetic stand-ins](../docs/synthetic-app-data.md) in tests) |

Silver and gold tables (`data/sample-clean-data`, `data/gold`) and app sessions
(`data/frontend`) are outputs: rebuild them locally with the commands below or use the
accepted runs in the cleaned bucket ([WORKFLOW.md](../infra/WORKFLOW.md)). App webcam
sessions are recordings of real people and must not be committed.

## Clean a clinical dataset at a path

Run from the repository root:

```powershell
python -m data_pipeline.clinical "data/sample-raw-data/UI-PRMD/Segmented" --segmented --output "data/sample-clean-data"
python -m data_pipeline.clinical "C:/datasets/UI-PRMD/Unsegmented" --no-segmented --output "data/clean-new-run"
```

The `clinical` command selects UI-PRMD, with sit-to-stand (`m05`) selected by default.
Use `--exercise standing_straight_leg_raise` to select `m06`, or `--exercise shoulder_abduction`
to select `m07` (one arm raised out to the side), instead.
This is a dataset directory, not an arbitrary joint-data file: the adapter needs
paired `Kinect/Positions` and `Kinect/Angles` files. Add future datasets as new
adapters, then register their selection in `clinical.py`; keep their source
parsing outside the shared schema and validation modules.

CLI arguments override environment variables, which override the config file.
The path and `--output` resolve from the repository root when relative. Other
overrides are `--source-unit m|cm|mm`, `--sample-rate-hz`, and
`--segmented` / `--no-segmented`. Without a path, the command uses the configured
input. A fully explicit run can use `--env-only` plus a path and `--output` to
avoid reading a settings file.

## KINECAL sit-to-stands

KINECAL has a separate command because its skeleton-frame files and register
have a different layout from UI-PRMD:

```powershell
python -m data_pipeline.kinecal download
python -m data_pipeline.kinecal clean
python -m data_pipeline.kinecal clean --groups FHs FHm --dataset-name kinecal_fallers
python -m data_pipeline.gold
```

Cleaning defaults to healthy adults (`HA`) and older non-fallers (`NF`). The
adapter uses source millisecond clocks, maps measured Kinect v2 limb joints to
MediaPipe axes in metres and centres them on the measured hip midpoint. It omits
NotTracked joints, retains inferred joints and uses the shared sit-to-stand
segmentation and canonical silver schema. Raw frames are ignored by Git.

The protocol has no reviewed form labels. `assumed_normal` records that its
`correct=True` value is a cohort assumption, with `reviewed=None`. This must not
be interpreted as ground-truth form quality, including for faller recordings.
Gold preserves that provenance. `kinecal` participants are split equally between
train_pool and test on first assignment; previous assignments are retained.
Fallers stay a separate source, held out by the single-class default.

The app's sit-to-stand model (kinecal-v4) fits KINECAL train-pool reps as correct
examples (`--fit-assumed-normal`), alongside the labelled UI-PRMD reps and synthetic
faults made from train-pool correct reps by `data_pipeline/synthetic.py`. KINECAL test
reps measure false alarms. See the
[sit-to-stand model](../form-analysis-model/README.md#sit-to-stand-model-kinecal-v4)
for the recipe and the command that builds the synthetic faults.

## Ingest the new balance and leg-raise datasets

These commands ingest downloaded, **extracted** datasets into the canonical silver
tables. They do not train or enable a new exercise model. Existing sit-to-stand
commands and output names remain the defaults. Each new exercise gets a separate
output folder; existing Parquet files are refused rather than overwritten.

### KINECAL eyes-open balance trials

Download from [PhysioNet KINECAL 1.0.3](https://physionet.org/content/kinecal/1.0.3/).
The directory passed to `--raw` must contain `register.csv` and the nested
`kinecal/<participant>/<participant>_<movement>/skel/*.txt` files. Keep the
original names and nesting. Depth images are unnecessary.

| `--exercise` | Source movement folder suffix | Output folder |
|---|---|---|
| `single_leg_balance` | `Unilateral-Stance-Eyes-Open` | `kinecal_single_leg_balance` |
| `tandem_stance` | `Tandem-Balance` | `kinecal_tandem_stance` |
| `semi_tandem_stance` | `Semi-Tandem-Balance` | `kinecal_semi_tandem_stance` |

```powershell
python -m data_pipeline.kinecal clean --raw "data/sample-raw-data/kinecal" --exercise single_leg_balance
python -m data_pipeline.kinecal clean --raw "data/sample-raw-data/kinecal" --exercise tandem_stance
python -m data_pipeline.kinecal clean --raw "data/sample-raw-data/kinecal" --exercise semi_tandem_stance
```

The optional skeleton-only downloader also accepts the same `--exercise` choices.
Cleaning defaults to healthy adults and older non-fallers (`HA NF`); to include
all available cohorts, add `--groups HA NF FHs FHm`. A missing movement for an
individual participant is skipped; no matching recordings is an error.

Balance trials retain every source frame, the source millisecond clocks, metre
scale, and measured hip offsets. The mapper writes MediaPipe-compatible axes
and joint IDs for the 12 measured limb joints supported by the existing mapping.
Missing joints are omitted. Kinect foot joints are not equivalent to MediaPipe
heel/toe landmarks; those landmarks are not fabricated. In particular, precise
heel-to-toe contact needs separate validation before tandem-stance coaching.

`rep_annotations.parquet` is intentionally empty for balance trials, with
`segmentation=none`: the dataset supplies neither reviewed form labels nor hold
boundaries. Fall history must not be converted to exercise correctness. Future
hold detection and balance-specific features must also use the preserved
`hip_world_offset` when measuring global sway; per-frame hip-centred landmarks
alone remove that translation.

### UI-PRMD standing straight-leg raises

Download the Kinect **Segmented Movements** and **Incorrect Segmented Movements**
archives from the [UI-PRMD dataset page](https://www.idahofallshighered.org/vakanski/ui-prmd.html).
Extract both below a common input directory, keeping each archive's
`Kinect/Positions` and `Kinect/Angles` pairs. The command recursively finds `m06`
files and excludes `m05` and other movements.

```powershell
python -m data_pipeline.clinical "data/sample-raw-data/UI-PRMD/Segmented" --exercise standing_straight_leg_raise --segmented --source-unit cm --output "data/sample-clean-data"
```

This writes `ui_prmd_standing_straight_leg_raise` with dataset-provided
correct/incorrect labels, one repetition per segmented file. Participants keep
their original IDs across exercises. Full recordings can be ingested using
`--no-segmented`, but have no supplied repetition boundaries, so their annotation
table is empty.

The command above uses centimetres, matching the team's export (the same archives
as the shoulder abduction command below). The paper describes millimetres, so check
a newly downloaded export's scale and pass `--source-unit mm` only if it really is
in millimetres. Positions and local rotations are reconstructed through the
existing Brekel kinematics and normalized to hip-centred MediaPipe axes in metres.

### UI-PRMD shoulder abduction

`m07` is read the same way from the same segmented archives: 10 people, each with
10 correct and 10 incorrect single-arm raises, one repetition per file. The
repository's export is centimetre-sized (shoulders about 0.33 m apart with `cm`),
so pass `--source-unit cm`:

```powershell
python -m data_pipeline.clinical "data/sample-raw-data/UI-PRMD/Segmented" --exercise shoulder_abduction --segmented --source-unit cm --output "data/sample-clean-data"
```

This writes `ui_prmd_shoulder_abduction`. People do not all use the same arm
(s01 raises the right arm, s10 the left), so later feature code must find the
moving arm per repetition.

`gold.py` computes sit-to-stand features only and skips these exercises; they go
through `exercise_gold.py` instead (below), which feeds the shoulder abduction and
side leg raise models.

**AWS:** use `infra.scripts.exercise_data` to persist selected raw skeletons in
bronze and `infra.scripts.exercise_run` to run four silver workflows followed by
measurement gold on Fargate. Gold now has a separate `movement_features` table for
these exercises, with nullable labels and trial/rep boundaries. Existing
sit-to-stand gold and training remain separate. See the commands and feature/split
contracts in [the cloud workflow guide](../infra/WORKFLOW.md#new-exercise-ingestion-status).

## Download YouTube videos

The curated raw dataset manifest is
[`data_pipeline/manifests/youtube.json`](manifests/youtube.json).
It contains 5 source videos and 18 sit-to-stand clips with 25 hand-reviewed reps
(17 correct, 8 incorrect). Every rep has `status: "reviewed"`; four clips have no
clip-level status, but their reps are reviewed. The manifest's top-level
`annotation_status` and `description` still say "unreviewed"/"candidate" from when
it was first transcribed; the per-clip and per-rep fields are what the pipeline uses.

```powershell
python -m data_pipeline.youtube --manifest data_pipeline/manifests/youtube.json --validate-only
python -m data_pipeline.youtube --manifest data_pipeline/manifests/youtube.json
```

Saving uses this layout (the actual video extension can differ):

```text
data/sample-raw-data/youtube/
  manifest.json                 # generated snapshot of data_pipeline/manifests/youtube.json
  -w4DXEG-E7M.mp4                # complete source video
  -w4DXEG-E7M.info.json          # all exercise clips/reps referencing this video
  rBslnsgKjGc.mp4
  rBslnsgKjGc.info.json
  downloaded.txt                # one archive shared across all exercises
```

All originals and metadata live in one flat raw directory, named by YouTube ID.
Each source is downloaded once regardless of how many exercises it contains.
Exercise grouping lives in each clip's `exercise_id` in the manifest and metadata.
For example, sit-to-stand and chair-squat clips can both reference `ITv-_BkcrD0`
without creating another video file. A clip is an annotated interval within the
original video, not a separate media file. All clip and repetition timestamps
therefore remain in the original video's clock, with no offset conversion.
Existing files in other layouts are left untouched; there is no automatic migration.

The curated `data_pipeline/manifests/youtube.json` is versioned in Git. Downloaded media,
source metadata, the generated manifest snapshot and the archive are ignored in
this default directory. Edit the curated manifest rather than the output snapshot.
A custom `--output` directory
needs its own Git exclusion. `--manifest` reads the supplied file and saves a
normalized millisecond snapshot alongside the downloaded assets in the output directory.

Editable clip and repetition boundaries use `start_time` and `end_time` as
`HH:MM:SS` strings, optionally with 1-3 fractional digits, e.g. `00:07:03.125`.
Hours have at least two digits; minutes and seconds range from 00 to 59. Keep both
boundaries null when unknown. On loading, the pipeline converts these fields to
integer `start_ms` and `end_ms` in memory without changing the editable file.
Generated `manifest.json` and `.info.json` files use milliseconds. Generated
millisecond manifests can also be read, but never mix both field styles in one interval.

Clip boundaries refer to the original video, start inclusive and end
exclusive. These are instructions for future extraction, not physical video cuts
or verified repetition annotations. Keep the original video as raw data; create
derived clips and pose tables separately. A clip used as a canonical recording
will need a source-offset mapping, participant identity and reviewed exercise ID.
Missing Shorts boundaries must be reviewed before extraction. Do not infer
`RepAnnotation.correct` from these candidate clips. Overlapping intervals and
known shared participants must stay in the same training split.

### Repetition timestamps

Raw manifest version 2 nests a `repetitions` list inside each clip. Reps inherit
the parent clip's `video_id` and `exercise_id`, and use the original video's clock.
An empty list means no individual reps have been annotated for that clip.
All 25 current reps were added by hand after watching the clips and are marked
`reviewed`. New multiple-rep clips need individual boundaries added the same way;
the pipeline does not divide them into guessed equal-duration reps.

For example, **if review establishes** reps at 0-6 seconds and 7-9 seconds, add
entries like this (replace `VIDEO_ID` with the actual manifest source ID):

```json
{
  "clip_id": "example_clip",
  "video_id": "VIDEO_ID",
  "exercise_id": "sit_to_stand",
  "start_time": "00:00:00",
  "end_time": "00:00:09",
  "repetitions": [
    {"rep_id": "example_rep_01", "start_time": "00:00:00", "end_time": "00:00:06", "status": "reviewed", "correct": true},
    {"rep_id": "example_rep_02", "start_time": "00:00:07", "end_time": "00:00:09", "status": "reviewed", "correct": null}
  ]
}
```

Use a unique `rep_id` for each annotation. `status: reviewed` means the interval
has been checked, not that the exercise was performed correctly. Do not count
the rise-only and full-cycle views of the same movement as separate reps.
The separate `correct` field describes movement quality: `true` for correct,
`false` for incorrect, and `null` or omitted when unknown. It is retained in
generated metadata independently of review status.

After editing `data_pipeline/manifests/youtube.json`, synchronize existing sidecars without network
access or redownloading videos:

```powershell
python -m data_pipeline.youtube --manifest data_pipeline/manifests/youtube.json --sync-metadata
```

Each `<video_id>.info.json` gains a `movemint` block containing all that video's
`clips` with nested `repetitions`, annotation status and time convention. Original yt-dlp
fields and chapters are preserved. The MP4 remains the original raw video; its
timestamps live in these JSON sidecars rather than being embedded in the media.
An edited manifest is the source of truth: synchronization replaces the previous
`movemint` block, including removing deleted annotations. It also saves a copy of
the manifest in `--output` when using a different directory.

Manifest downloads synchronize annotations even for already archived videos and
successful sources in a partially failed batch. Missing `.info.json` files are
reported and skipped. Repetition boundaries must be nonnegative integer
milliseconds, end after start, lie within their parent clip, and not exceed the
source's known duration. JSON replacements are atomic per file; the entire batch is not atomic.

Rerunning the command skips archived videos. The archive does not check that
files still exist: if you manually remove media, remove its corresponding archive
entry before retrying. A failed run can leave completed downloads and resumable
partial files; rerun the same command to continue.

Install dependencies with `python -m pip install -r requirements.txt`, then run:

```powershell
python -m data_pipeline.youtube "https://www.youtube.com/watch?v=VIDEO_ID"
python -m data_pipeline.youtube "https://youtu.be/VIDEO_ID" "https://youtu.be/ANOTHER_ID" --output "data/raw-videos"
```

The default output directory is `data/sample-raw-data/youtube`. Downloads use
this directory directly; there are no exercise folders or `--exercise` option.
Each video is named by its YouTube ID and has an accompanying `.info.json` file.
The shared `downloaded.txt` tracks completed downloads so repeated runs skip them. Existing video and metadata
files are not overwritten; interrupted downloads can resume. Individual video,
Shorts, live-video, and embed URLs are accepted; playlists, channels, and search
queries are rejected.

The downloader uses [yt-dlp's Python API](https://github.com/yt-dlp/yt-dlp#embedding-yt-dlp).
It selects a combined MP4 video/audio stream when available, then another combined
format, then video-only MP4 or another video-only format. Pose extraction needs no
audio, and these selections avoid requiring FFmpeg merging. Install Deno on your PATH
for full YouTube support, or use Node.js 22+ on PATH (also enabled by this command).
The `yt-dlp[default]` dependency includes the matching
JavaScript components. See [yt-dlp dependencies](https://github.com/yt-dlp/yt-dlp#dependencies).

This command produces **raw videos**. Use `youtube_pose` below to extract cleaned
pose tables from the downloaded originals and their curated annotations.

## Extract YouTube poses with MediaPipe

To run extraction on AWS with verification and an accepted-run record, use the
[cloud workflow](../infra/WORKFLOW.md): `prepare youtube` uploads the cached videos,
sidecars and manifest, then the workflow runs `youtube_pose.run_pipeline(...)` on Fargate.
The CLI accepts local paths or S3 URIs for `--manifest`, `--raw-dir`, and `--output`;
the MediaPipe model remains a local file. Relative local paths use the repository root.

For raw assets already uploaded to S3, run extraction directly without Terraform
or a new upload (replace the example locations with your own):

```powershell
python -m data_pipeline.youtube_pose --manifest s3://RAW-BUCKET/uploads/RUN/youtube/manifest.json --raw-dir s3://RAW-BUCKET/uploads/RUN/youtube --output s3://CLEANED-BUCKET/runs/NEW-RUN
```

Remote manifests, videos, and sidecars use temporary local staging, removed on
success or failure. Only videos referenced by selected clips are staged, once per
source. Recordings preserve their original S3 video URIs after staging is removed.
Provide credentials through the execution environment; Terraform discovery and
local AWS CLI credential export belong to the development runner.

Install the pose dependencies in an activated virtual environment, then run:

```powershell
python -m pip install -r requirements.txt   # repository root; includes mediapipe and av
python -m data_pipeline.youtube_pose --download-model
```

The default manifest is `data_pipeline/manifests/youtube.json`, raw videos
are read from `data/sample-raw-data/youtube`, and the output is:

```text
data/sample-clean-data/youtube/
  recordings.parquet
  pose_frames.parquet
  rep_annotations.parquet
```

`--download-model` downloads Google's full float16 v1 Pose Landmarker model to
`data/models/pose_landmarker_full.task` only if missing. After that, extraction is
offline. Supply a different compatible local `.task` file with `--model`.
Model SHA-256, MediaPipe/PyAV versions and a normalized-manifest hash are stored
in Parquet metadata. Model files and the default generated outputs are Git-ignored.

```powershell
python -m data_pipeline.youtube_pose --manifest data_pipeline/manifests/youtube.json --raw-dir data/sample-raw-data/youtube --output data/another-clean-run
# Select a clip; use '=' because this particular ID starts with '-'.
python -m data_pipeline.youtube_pose --clip-id=-w4DXEG-E7M_01 --output data/single-clip-run
```

Existing output tables are refused before inference. Use a fresh output directory
for each run. The shared writer validates all rows before writing the three
tables; writing the three files is not atomic. This adapter materializes the
selected poses in memory, so select smaller sets of clips for large collections.

Each clip becomes a **logical recording** with one exercise. No physical clips
are created and raw files remain unchanged. Canonical frame indices start at
zero within that interval and timestamps are elapsed milliseconds from the
annotated clip start. The `clip_sources` metadata in each Parquet file records
`source_first_frame`, `source_start_ms`, and `source_end_ms`. Recover source indices
with `frame_index + source_first_frame`, and source timestamps with
`timestamp_ms + source_start_ms`. This mapping also applies to rep boundaries.
PyAV decodes presentation timestamps; timestamp values are not reconstructed
from a fixed FPS. The final frame's duration comes from decoded duration, falling
back to the stream's average frame rate only if that duration is unavailable.
Missing, decreasing, or duplicate millisecond timestamps and out-of-video clip
boundaries fail the run. Video timestamps are relative to the first decoded frame.

MediaPipe runs synchronously in VIDEO mode with fresh tracking state per clip.
It supplies 33 image and world landmarks with confidence values; metric world
landmarks pass through the shared hip-centering normalization. Image coordinates
are stored separately. Missing or ambiguous detections retain their frame row
with `pose_detected=false` and null landmark lists. These are estimated hip-relative
coordinates, not calibrated room positions. No smoothing or body-size scaling
is applied after MediaPipe's own inference/tracking.

The detector requests up to two poses and accepts a frame only when exactly one
is returned. This does not prove participant identity or detect every bystander.
For multiple people or split-screen footage, optionally add a fixed normalized
`"roi": [left, top, right, bottom]` to the clip, e.g. `[0.5, 0, 1, 1]` for the right
half. Inspect the footage before selecting it. Image coordinates are remapped to
the full video frame after cropping; world coordinates remain metric.
Optionally add a pseudonymous `participant_id` per clip. Otherwise the output uses
`youtube:unknown:<video_id>` as a conservative grouping placeholder, not a verified
identity. Keep shared participants and overlapping clips in the same dataset split.

All included repetitions require `status: reviewed` and boolean `correct`, as the
canonical schema requires known correctness. Unknown labels or unreviewed reps
fail instead of being guessed. To extract a clip without repetition labels, use
an empty `repetitions` list. Rep intervals become local half-open frame ranges
using the first decoded frame at or after each boundary; millisecond boundaries
are retained relative to clip start. Intervals containing no frames are rejected.

References: [MediaPipe Python guide](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker/python)
and [model bundles](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker#models).

## Run locally

From the repository root, with requirements installed in your Python environment:

```powershell
python -m pip install -r requirements.txt
python -m data_pipeline.clinical
```

The runner uses `data_pipeline/envs/.env.configs.local` by default. Configure input/output
locations, source unit, sample rate and segmented-file selection there. Each
execution writes the three validated Parquet tables under
`PIPELINE_OUTPUT_URI / dataset_name`. The local output base is
`data/sample-clean-data`, and `UIPRMDMapper.dataset_name` is `ui_prmd`, so
the output directory is `data/sample-clean-data/ui_prmd/`.

The local default selects `UI-PRMD/Segmented` with `PIPELINE_SEGMENTED=true`.
Both `Segmented` and `Unsegmented` contain `Kinect/Positions` and
`Kinect/Angles`. Each segmented m05 episode becomes one recording with one
full-interval repetition annotation. To process full recordings instead, set
`PIPELINE_INPUT_URI=data/sample-raw-data/UI-PRMD/Unsegmented` and
`PIPELINE_SEGMENTED=false`; those files have no supplied repetition boundaries.

```powershell
python -m data_pipeline.clinical --config data_pipeline/envs/.env.configs.local
```

Process environment variables override file values. Relative data paths resolve
from the repository root, independently of the shell's working directory. Config
files support literal `KEY=value`, matching outer quotes and full-line comments;
they do not expand shell expressions or variables. Errors return exit status 1,
including attempted overwrites. Writes are not atomic; a failed run can leave
partial files, so choose a fresh `PIPELINE_OUTPUT_URI` for a retry or another run.

The cloud workers call the same module with `--env-only` and S3 URIs
([WORKFLOW.md](../infra/WORKFLOW.md)). Python callers can use
`run_pipeline(PipelineConfig.load(None))`; the storage abstraction handles both
paths and URIs, so infrastructure code stays separate from the mapper.

## Python API

`UIPRMDMapper` implements the three `ClinicalDatasetMapper` methods for Kinect
sit-to-stand (`m05`). Run from the repository root with the requirements installed:

Every concrete mapper must define a nonempty string `dataset_name`, either as a
class constant (for example, `dataset_name = "ui_prmd"`) or a property. Use it for
the `source_dataset` field in recording rows and provenance metadata. For writing,
names must start with a letter or number and contain only letters, numbers,
underscores or hyphens, so they represent a single output folder.

```python
from data_pipeline.adapters.ui_prmd import UIPRMDMapper

mapper = UIPRMDMapper(
    "data/sample-raw-data/UI-PRMD/Segmented",
    source_unit="cm",
    segmented=True,
)
tables = mapper.map()  # validated Arrow tables, no writes
paths = mapper.write_parquet()  # loads settings; writes output_uri / dataset_name
```

The shared writer always appends `dataset_name` to the configured output base.
It loads the local settings and process-environment overrides by default, or
accepts an explicit `PipelineConfig`. Its `output_uri` supports local paths,
`file://` URIs, `s3://bucket/key` URIs, or an injected `pyarrow.fs.FileSystem`
with a native path. The reader uses the same abstraction. For example:

```python
from data_pipeline.shared.config import PipelineConfig

config = PipelineConfig(
    input_uri="s3://movemint-raw/ui-prmd",
    output_uri="s3://movemint-silver/poses",
)
mapper = UIPRMDMapper(config.input_uri, source_unit=config.source_unit)
paths = mapper.write_parquet(config=config)  # s3://movemint-silver/poses/ui_prmd/
```

Arrow handles AWS credentials through its credential provider chain. Configure
credentials outside the pipeline. No adapter-specific disk writes are used.
These three writes are not atomic; publish only after successful completion.

## Coordinates and cleaning

The [dataset paper](https://doi.org/10.3390/data3010002) specifies a 30 Hz
Kinect stream, 22 joints, an absolute waist/root, parent-relative offsets and
orientations for the other joints, and YXZ Euler rotations. Both Positions and
Angles files are required. Forward kinematics composes each child's local
transform with its parent's world transform. The implementation takes angle
columns as XYZ degrees and uses `Rz(z) @ Rx(x) @ Ry(y)` with column vectors
(the BVH ZXY channel order Brekel exports), recorded in Parquet metadata `kinematics`.

The paper's YXZ wording read as `Ry @ Rx @ Rz` was checked against the data
and rejected: across m05 s01–s05 it put the ankles above the hips in 47% of sampled
frames and crossed the legs when seated. ZXY gives 0% of either, and the hip-above-ankle
rise (~42 cm) matches the root's independent vertical travel (`hip_world_offset`, ~41 cm).
Of the six orders and their inverses, only ZXY passes both checks.

**Unit discrepancy:** the paper describes millimetres, but this local export has
thigh/shin offsets around 30–40 and root depth around -230, consistent with
centimetres (roughly 0.3–0.4 m limbs and 2.3 m camera distance). The adapter
defaults to `cm` for this sample; this is an inference from the supplied data.
Select `mm` for a confirmed millimetre export. Units are never guessed per frame
or per subject and the chosen source unit is stored in metadata.

The Brekel adapter converts `(X,Y,Z)` to `(X,-Y,-Z)` (x image-right, y down,
z away from camera), scales to metres, then subtracts the measured left/right
hip midpoint every frame. Brekel's axis convention is an explicit adapter
assumption; native Kinect camera coordinates use different signs, so the generic
`kinect_world_to_mediapipe` helper defaults to `(-X,-Y,Z)` and accepts an override.
No body-size scaling, clipping, interpolation, smoothing, or temporal resampling
is applied to the stored world coordinates.

Only the 12 corresponding limb articulation points are retained:

| UI-PRMD index (zero-based) | MediaPipe ID | Joint |
|---|---|---|
| 7 / 11 | 11 / 12 | left / right shoulder |
| 8 / 12 | 13 / 14 | left / right elbow |
| 9 / 13 | 15 / 16 | left / right wrist (hand segment origin) |
| 14 / 18 | 23 / 24 | left / right hip |
| 15 / 19 | 25 / 26 | left / right knee |
| 16 / 20 | 27 / 28 | left / right ankle (foot segment origin) |

Faces, fingers, heels and foot-index points are omitted. Kinect toes are not
assumed to match MediaPipe's exact foot-index landmark. Image landmarks and
confidence values stay null because the export does not provide them.
Nonfinite joints are omitted; unavailable hips make a frame a failed detection.
Missing parent rotations invalidate descendants. Every source frame keeps its
index. Blank/malformed rows, missing angle files, mismatched frame counts and
duplicate source IDs are rejected rather than silently discarded.

Timestamps use `round(frame_index * 1000 / 30)`; duration uses the exclusive
boundary `round(frame_count * 1000 / 30)`. Timing and coordinate provenance are
stored in all three Parquet files alongside schema version 3.
`hip_world_offset` keeps each frame's hip midpoint (MediaPipe axes, metres, sensor
frame) from before re-centring, so global pelvis motion is not lost.

## Silver contract (schema version 3)

Every adapter must make each dataset folder look the same to gold and model code:

- `exercise_id` uses the canonical spelling in `shared/schema.py` `EXERCISE_IDS`
  (`sit_to_stand`, `shoulder_abduction`, `side_leg_raise`, `standing_straight_leg_raise` and the
  three balance trials). Mappers reject other IDs unless a registry is passed explicitly.
- `parquet_metadata()` returns every key in `REQUIRED_METADATA_KEYS`; `map()` fails otherwise:

  | Key | Values |
  |---|---|
  | `source_dataset` | dataset folder name |
  | `sensor` | e.g. `kinect_brekel`, `mediapipe_pose` |
  | `pose_model_version` | names the one pose extraction in this folder, e.g. `mediapipe_1.1.1\|model_5134a3aa` |
  | `landmark_mapping` | how source joints became MediaPipe IDs |
  | `world_origin` | origin of `world_landmarks` |
  | `timestamp_source` | `derived_fixed_rate` (also needs `nominal_fps`) or `source_pts` |
  | `segmentation` | `dataset_segmented`, `manual_review` or `none` |

  Adapters may add extra keys (e.g. YouTube `clip_sources`, `frame_mapping`).
- One pose extraction per dataset folder. Re-extracting with another model writes a
  new folder with a new `pose_model_version`.
- `RepAnnotation.label_source` is `dataset` or `manual_review`; `reviewed` is required
  for `manual_review` and null for dataset labels.
- `PoseFrame.hip_world_offset` is null when the extractor has no global hip position
  (MediaPipe world landmarks are already hip-centred).
- Landmark `visibility` null means "sensor gives no confidence; treat as present".
  Otherwise a joint is present when visibility >= `MIN_VISIBILITY` (0.5).
- Frame indices may be local to a logical clip recording; the offset to the original
  video is recorded in adapter metadata.

Adding a dataset: subclass `ClinicalDatasetMapper`, use the canonical exercise ID,
and fill the required metadata. Gold and model code should need no changes.

## Matching YouTube / MediaPipe

Use **pose_world_landmarks**, which MediaPipe provides in metres relative to
the hips, as documented in the
[Pose Landmarker guide](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker/python).
Convert them to schema dictionaries with IDs 0–32 and run the same
`normalize_world_landmarks` function from `shared/coordinates.py`. Preserve real video
timestamps and confidence values; keep image landmarks in their separate field.

For a model trained across sources, select the shared 12 IDs by ID (not list
position), with masks for missing points. Keep the canonical silver data metric.
If body-size or viewpoint invariance is needed, create separate model features
such as joint angles or recording-level bone-length-scaled coordinates and apply
the identical transformation to both sources. Fit any learned normalization
only on training participants. The common schema does not remove sensor bias or
MediaPipe's monocular depth errors, and these healthy subjects do not establish
performance for older adults.

## Repetitions

UI-PRMD's `Unsegmented` export contains complete multi-repetition sequences with
no supplied boundaries. If it is ingested (`--no-segmented`), `map_rep_annotations`
yields no rows for these files; it does not invent ten equal-length repetitions. If official segmented
files are added, use `segmented=True`: each episode becomes its own recording,
with one full-interval repetition, index 0, and `correct=False` for `_inc` files.
Full and segmented sources are selected separately to avoid duplicating training
examples. Split by dataset-qualified participant ID across all episodes and
correct/incorrect variants.

Run checks with `python -m pytest data_pipeline/tests -q`.

## Gold layer

Gold turns silver Parquet into one row per rep for the sit-to-stand correct/incorrect
models. The spec is `data_pipeline/diagrams/gold_schema.dbml`; the build guide is `a2-final:a2/CLAUDE.md`.

```bash
python -m data_pipeline.gold                          # every dataset under GOLD_INPUT_URI
python -m data_pipeline.gold --datasets ui_prmd youtube --seed 490 --n-test 2
python -m pytest data_pipeline/tests -q
```

Defaults come from `GOLD_*` keys in `data_pipeline/envs/.env.configs.local` (CLI > env > file).

**Inputs.** Each `<silver_base>/<dataset>/` folder with the three silver tables. A dataset
with `segmentation=none` or 0 rep annotations is skipped with a warning (the unsegmented
`clean-new-run` set is not used). `exercise_id` is canonicalized through
`EXERCISE_ALIASES`; unknown IDs fail. `pose_model_version` and `sensor` metadata are required.

**Outputs.** `<GOLD_OUTPUT_URI>/<gold_run_id>/{rep_features,rep_baselines,participant_splits}.parquet`,
then `<GOLD_OUTPUT_URI>/LATEST` naming the run. `gold_run_id = gold-<UTC time>-<hash of silver
paths and sizes>`. Existing files are refused. Parquet metadata records the gold run, silver
input, per-dataset silver versions, `timestamp_source`, resampled-rep counts, skipped datasets
and the feature constants.

**Features** (`shared/features.py`, `fs_v1`). Only the 12 common joints (11–16, 23–28), by
`joint_id`. A joint is present when finite and visibility is null or ≥ `MIN_VISIBILITY`.
Each signal uses the frames where its own joints are present; interior gaps of ≤ 3 frames
are interpolated, longer gaps are not. Time is `timestamp_ms`; uneven frame intervals
(spread > 20% of the median) are resampled to the median interval before Savitzky–Golay
smoothing (window ≤ 7, order 2; none below 5 samples).

- Knee = mean of left/right hip-knee-ankle angles; hip = mean shoulder-hip-knee angles. When one
  leg is visible in fewer than half the frames (the far leg in a side view), both use the visible
  leg (`signal_leg`), asymmetry is NULL, and the hidden leg doesn't count against `detection_rate`.
- `start_posture`, `rise_duration_ms`, `rise_frac` time the stand-up phase, whether the rep starts
  standing (UI-PRMD) or seated (YouTube).
- `knee_peak_velocity_norm` = peak knee velocity × duration / knee ROM (dimensionless).
- `camera_view` is copied from silver `Recording` (reporting only).
- `trunk_lean_max_deg` is against the camera vertical; webcam tilt is not corrected.
- `pelvis_rise_m` and `jerk_norm` use **hip height above the ankle midpoint**, because silver
  world landmarks are hip-centred every frame (the hip trajectory is always zero). MediaPipe
  has no global hip position, so this is the cross-source definition.
- NULLs: a feature is NULL when its joints are missing or there are too few samples, and
  `jerk_norm` is NULL when `pelvis_rise_m` < 1 mm. Nothing is zero-filled. Relative features
  are NULL without a nonzero baseline.

**Quality.** `too_short` (< 500 ms), then `missing_joint` (a required joint absent in every
frame), then `low_detection_rate` (< 90% usable frames). `was_resampled` marks reps whose frames
were put on a uniform time grid. `missing_joint` is checked before the
detection rate because a missing joint also drives the rate to 0 and is the more useful reason.
Unusable reps stay in the table with `is_usable=false`.

**Baselines** (`first_n_reps`). Per participant, the first 3 usable reps in (recording, rep) order
are the reference, like the app's calibration step: medians of knee ROM, hip ROM, trunk lean,
knee asymmetry and duration, plus the max knee ROM. Rows get ratios (`knee_rom_ratio_to_baseline`,
`rep_duration_ratio_to_baseline`, `knee_rom_pct_of_person_max`) and deltas (`trunk_lean_delta_deg`,
`knee_asymmetry_delta_deg`). Labels are never read, so test participants get baselines too.
UI-PRMD has no time order between files, so its "first" reps can include incorrect ones.
Training (`form-analysis-model`) instead picks each person's reference reps by label, standing in
for the clinician-approved baseline session the app records.

**Synthetic reps** (`GoldSyntheticRepFeatures`, `SYNTHETIC_REP_SCHEMA`) are made by
`python -m data_pipeline.synthetic` from correct train-pool reps. They're training-only and never
written into `rep_features`. Design and first results:
[2026-11-22 experiment](../docs/experiments/2026-11-22-synthetic-faults.md).

**Splits and leakage.** Drawn within each dataset (`numpy` seed, sorted IDs). Datasets with
one label class go entirely to `test` (KINECAL cohorts use a held-out fraction). `cv_fold` numbers train_pool participants,
one per fold (LOSO). With a previous split (`--previous-split`, default `LATEST`), existing
participants keep their role and fold; changing a role needs a new `split_version`. Split
columns never go on rep rows; training joins on `participant_id`.

**UI-PRMD leg kinematics.** An earlier silver build composed joint rotations in the wrong order,
which put seated ankles above the hips and inflated `pelvis_rise_m` to ~1.2 m. Silver now uses ZXY
(see "Coordinates and cleaning"). Gold runs built before the fix should be deleted, not compared.

## Frontend sessions (app webcam -> inference gold)

The React app runs MediaPipe Tasks in the browser (`@mediapipe/tasks-vision`, `PoseLandmarker`
in VIDEO mode) and posts **landmarks only**; video never leaves the device. Sessions are unlabeled:
the output is model-ready features per automatically segmented rep, with no `correct` label.

On AWS, batches of landed sessions run through the frontend workflow
([WORKFLOW.md](../infra/WORKFLOW.md#frontend-sessions)), which verifies both stages
before accepting a run.

```text
POST JSON -> land   -> data/frontend/landing/<participant_id>/<session_id>.json      (bronze, as received)
          -> silver -> data/frontend/silver/<run_id>/frontend/{recordings,pose_frames,rep_annotations}.parquet
          -> gold   -> data/frontend/gold/<run_id>/{session_calibrations,session_rep_features,rep_baselines}.parquet
```

```powershell
python -m data_pipeline.frontend land session.json          # what the backend endpoint does per POST
python -m data_pipeline.frontend run                        # all landed sessions -> new silver + gold run
python -m data_pipeline.frontend gold data/frontend/silver/<run_id> --baselines <earlier rep_baselines.parquet>
python -m data_pipeline.tests.frontend_fixtures example.json # write a synthetic example payload
```

Locations come from `FRONTEND_LANDING_URI`, `FRONTEND_SILVER_URI` and `FRONTEND_GOLD_URI`
(`data_pipeline/envs/.env.configs.local`, overridable by environment and CLI, `s3://` supported).
`data/frontend/` is Git-ignored. The backend can call `land_payload(request_body, landing_uri)`
directly; it validates the contract and refuses to overwrite an existing session.

### Payload contract (`payload_version: "1"`)

```json
{
  "payload_version": "1",
  "session_id": "3f2a9c1e-...",              // 1-64 of [A-Za-z0-9_.-]
  "participant_id": "u_8d1f",                // pseudonymous, no PII; stored as frontend:<id>
  "exercise_id": "sit_to_stand",
  "captured_at": "2026-10-23T14:00:00Z",     // timezone required
  "camera_view": "oblique",                  // front | oblique | side | null
  "calibration": {"start_ms": 0, "end_ms": 3000},   // standing still facing the camera; or null
  "client": {"tasks_vision_version": "1.1.1",   "model": "pose_landmarker_full",
             "num_poses": 2, "video_width": 640, "video_height": 480, "user_agent": "..."},
  "frames": [
    {"t_ms": 0.0, "n_poses": 1,
     "image": [[x, y, z, visibility, presence], ...33],   // or null
     "world": [[x, y, z, visibility, presence], ...33]}   // or null
  ]
}
```

`t_ms` is the video frame's time since the session started (use `requestVideoFrameCallback`'s
`mediaTime`, not `Date.now()`). Request `numPoses: 2` and send `n_poses` honestly: a frame counts
as detected only when exactly one pose was found. A minimal capture loop:

```js
const landmarker = await PoseLandmarker.createFromOptions(vision, {
  baseOptions: { modelAssetPath: "pose_landmarker_full.task", delegate: "GPU" },
  runningMode: "VIDEO", numPoses: 2 });
const row = (p) => [p.x, p.y, p.z, p.visibility ?? null, p.presence ?? null];
let t0 = null;
const onFrame = (now, meta) => {
  t0 ??= meta.mediaTime;
  const r = landmarker.detectForVideo(video, now);
  frames.push({ t_ms: (meta.mediaTime - t0) * 1000, n_poses: r.landmarks.length,
                image: r.landmarks.length === 1 ? r.landmarks[0].map(row) : null,
                world: r.worldLandmarks.length === 1 ? r.worldLandmarks[0].map(row) : null });
  video.requestVideoFrameCallback(onFrame);
};
video.requestVideoFrameCallback(onFrame);
```

### Silver

`adapters/frontend.py` (`FrontendSessionMapper`) writes one recording per session through the shared
writer and validation. Frames are sorted by `t_ms`, rounded to ms, and duplicate or non-increasing
timestamps are dropped. Zero/multiple poses or a null coordinate give `pose_detected=false` with
null landmark lists. World landmarks are re-centred on the hip midpoint; nothing is smoothed,
interpolated, rotated or scaled. `rep_annotations` is empty and `segmentation` is `none`, so
`python -m data_pipeline.gold` skips this dataset. Metadata `session_sources` keeps each session's
calibration window, client info, payload SHA-256 and cleaning counts. One run must use a single
`pose_model_version` (`tasks_vision_<version>|<model>`).

### Calibration (`shared/calibration.py`)

From frames inside the calibration window: checks (in order) at least 15 frames, required joints
visible in >= 90% of frames, whole body inside the image in >= 90%, standing still (shoulder/ankle
spread <= 5 cm), standing (median knee >= 140 deg), and tilt <= 30 deg. Gravity's up is the median
mid-ankle -> mid-shoulder direction; if every check passes, world landmarks are rotated so it maps
onto MediaPipe's up `(0, -1, 0)`. This corrects `trunk_lean_max_deg` and `pelvis_rise_m`; joint angles
are unchanged. Otherwise the rotation stays identity and the failure is in `calibration_status`
on every rep row (`no_calibration`, `too_few_frames`, `joints_not_visible`, `out_of_frame`,
`not_still`, `not_standing`, `tilt_too_large`), so the app can ask the user to adjust the camera.

### Rep segmentation (`shared/segmentation.py`)

`segment_reps(knee_deg, t_s)` runs a hysteresis state machine on the smoothed knee angle: seated
< 120 deg, standing > 150 deg, states shorter than 0.2 s ignored. One rep per **stand-up**, in the
convention the recording starts in: standing -> seated -> standing for app sessions (calibration is
standing, like UI-PRMD), seated -> standing -> seated for recordings that start seated (YouTube). A rep
runs from the moment the person leaves the first hold to the moment they settle into the last one
(within 2 deg of each hold's extreme), so time spent holding still between reps isn't rep time. A
trailing half cycle (e.g. a final sit-down) is dropped. The segmentation signal averages whichever legs
are visible in each frame, so turning side-on mid-session doesn't hide reps. With a good calibration,
the standing threshold drops to the person's standing knee angle minus 15 deg (never below 130 deg)
for people who can't fully straighten their knees.

**Tracker flips.** Webcam MediaPipe sometimes returns a single upside-down skeleton (shoulders below
the hips, full visibility) right after losing the person for a frame. Before calibration, frames whose
trunk is more than 90 deg from up or whose ankles aren't at least 5 cm below the hips are treated as failed
detections and counted in `session_calibrations.frames_rejected_implausible`. (YouTube training silver
has none of these: 0 of 6,962 frames.)

### Gold

Each rep goes through the same `compute_rep_features` as training gold. `session_rep_features`
has every `rep_features` feature column with the same name and type, minus the three label columns,
plus the rep boundaries, `segmentation_method`, `calibration_status` and `camera_tilt_deg`.
**Personal baseline:** the first three usable reps per person (`first_n_reps`) fill the
`*_to_baseline` / `*_delta_*` columns. Pass `--baselines` with an earlier run's `rep_baselines.parquet`
to keep comparing each known person against their original reference; new people get a fresh baseline,
and the output table holds both. Only complete baselines (3 reps used) are carried forward; an
incomplete one is rebuilt rather than frozen. Schema: `GoldSessionRepFeatures` and `GoldSessionCalibration` in `data_pipeline/diagrams/gold_schema.dbml`. Known differences from training data (tilt correction, rep boundaries) are listed under "Two steps run only on app data" in [`diagrams/README.md`](diagrams/README.md#14-design-trade-offs-and-next-steps).
In the app, the form model's reference reps come from the clinician-approved baseline
session (`backend/app/baselines.py`), not from these first-three-rep baselines.

## REHAB24 video ingestion

`python -m data_pipeline.rehab24` reads the team's raw prefix
`s3://movemint-dev-raw-8e742d69cf8caccb807928ce66/datasets/REHAB24/v1/`
by default. The local reference layout is `data/sample-raw-data/REHAB24/`:

```text
Segmentation.csv
videos/Ex1/PM_114-Camera17-30fps.mp4
videos/Ex4/PM_124-Camera17-30fps.mp4
```

Only `videos/Ex1/` and `videos/Ex4/` originals named
`[C]PM_<id>-Camera17-30fps.mp4` or `...-Camera18-30fps.mp4` are selected.
Files ending `-transposed.mp4`, other exercises, other frame rates and unrelated
files are excluded before S3 pinning or video download. Video IDs must match
the CSV exactly. Partial batches are supported: annotations for absent videos
are ignored, while every selected video must have matching annotations.

Exercise 1 maps to `shoulder_abduction`; exercise 4 maps to `side_leg_raise`.
The semicolon-delimited CSV supplies participant IDs, repetition boundaries and
binary correctness (`1` -> true, `0` -> false). IDs use the `rehab24:` namespace;
both cameras and all exercises of a person share the same participant identity.
Camera18's view is orthogonal to Camera17's; varying orientation within a
recording produces a null recording-level view. Per-repetition source fields
(including subtype, extra-person flags and mocap errors) remain in Parquet metadata.

The adapter interprets `first_frame` and `last_frame` as one-based inclusive
source frame numbers and converts them to canonical `[first_frame - 1, last_frame)`.
This matches the endpoint convention used in a
[published REHAB24 audit](https://borowiecki.dev/pdf/2610.01188), section 2.1,
and the final annotation of `PM_103`, which ends at frame 3440 of its 3440-frame video.
This convention is recorded in metadata. Annotations refer to the published
30 FPS videos ([publisher](https://zenodo.org/records/13305826)); incompatible
decoded timelines and annotations beyond the end of a video fail validation.
Every selected video is decoded in a preflight pass before any MediaPipe inference.
An annotation ending at source frame N is valid for a video containing N frames.
Timestamps come from source presentation timestamps, including at rep boundaries.
Every decoded frame is retained, including gaps between repetitions. Missing or
ambiguous multi-person detections have null landmarks and `pose_detected=false`.
The detector accepts exactly one pose; it does not verify identity. MediaPipe
world landmarks remain in metres, recentered at the hip midpoint, with no
body-size scaling or rotation. Model, annotation and decoder provenance are stored.

For local development (install `requirements.txt` and supply the same pose model
used by the YouTube pipeline at `data/models/pose_landmarker_full.task`):

```powershell
python -m data_pipeline.rehab24 --raw-dir data/sample-raw-data/REHAB24 --output data/rehab24-silver
python -m data_pipeline.exercise_gold --silver data/rehab24-silver --output data/rehab24-gold --run-id rehab24-local
```

Silver contains `rehab24/{recordings,pose_frames,rep_annotations}.parquet` and
uses the existing version 3 schemas. Gold uses the exercise measurement contract,
`exercise_v5`, producing `movement_features.parquet` (reps), `balance_trials.parquet`
(empty here), `participant_splits.parquet` and `feature_dictionary.parquet`. Each supplied repetition retains its correctness
label. Measurements include shoulder elevation extrema/ROM, hip/knee extrema/ROM,
trunk lean and segment lengths, with valid-frame coverage and exclusion reasons.
Shoulder angles measure hip-shoulder-elbow elevation in 3D; they do not isolate a
clinical anatomical plane. Camera translation/sway stays null because MediaPipe
does not provide a measured absolute hip trajectory. Low-confidence joints are
excluded; arm repetitions use upper-body coverage and upper-arm scale checks.
Participant splits group all camera views of a person within an exercise. They use
the same seeded per-dataset draw as sit-to-stand: two held-out test participants by
default, with a unique LOSO `cv_fold` for each train-pool participant. Single-class
sources follow the shared splitter's policy. Assignments are keyed by exercise and
participant and carried forward using `--previous-split <participant_splits.parquet>`
(cloud: `--previous-run`). Old hash splits need an explicit fresh split under
`exercise_seeded_split_v2`; mixed-label datasets unable to hold out a person fail.
This gold is
separate from the sit-to-stand feature/baseline and training pipeline.

For version-pinned processing, verification and publication through the existing
infrastructure, see the REHAB24 commands in `infra/WORKFLOW.md`. All output paths
must be fresh: silver and gold refuse existing files.

