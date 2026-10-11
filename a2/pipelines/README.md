# UI-PRMD ingestion

## Run locally

From the repository root, with requirements installed in your Python environment:

```powershell
python -m pip install -r requirements.txt
python -m a2.pipelines.run
```

The runner uses `a2/envs/.env.configs.local` by default. Configure input/output
locations, source unit, sample rate and segmented-file selection there. Each
execution writes the three validated Parquet tables into a fresh directory under
`a2/data/processed/ui-prmd/`. Generated output is ignored by Git.

The local default selects `UI-PRMD/Segmented` with `PIPELINE_SEGMENTED=true`.
Both `Segmented` and `Unsegmented` contain `Kinect/Positions` and
`Kinect/Angles`. Each segmented m05 episode becomes one recording with one
full-interval repetition annotation. To process full recordings instead, set
`PIPELINE_INPUT_URI=a2/data/sample-raw-data/UI-PRMD/Unsegmented` and
`PIPELINE_SEGMENTED=false`; those files have no supplied repetition boundaries.

```powershell
python -m a2.pipelines.run --config a2/envs/.env.configs.local --run-id sample-001
```

Process environment variables override file values. Relative data paths resolve
from the repository root, independently of the shell's working directory. Config
files support literal `KEY=value`, matching outer quotes and full-line comments;
they do not expand shell expressions or variables. Errors return exit status 1,
including attempted overwrites. Writes are not atomic; a failed run can leave
partial files, so retry with a fresh run ID.

For future infrastructure, invoke the same module with `--env-only` and inject
these settings, replacing local locations with S3 URIs. Python callers can use
`run_pipeline(PipelineConfig.load(None))`. The existing storage abstraction
handles both paths and URIs; infrastructure code can remain separate from the
mapper and normalization logic.

## Python API

`UIPRMDMapper` implements the three `DatasetMapper` methods for Kinect
sit-to-stand (`m05`). Run from the repository root with the requirements installed:

```python
from a2.pipelines.dataset_mapper import UIPRMDMapper

mapper = UIPRMDMapper(
    "a2/data/sample-raw-data/UI-PRMD/Segmented",
    source_unit="cm",
    segmented=True,
)
tables = mapper.map()  # validated Arrow tables, no writes
paths = mapper.write_parquet("a2/data/processed/ui-prmd/run-001")
```

Use a fresh output directory for each run. The shared writer accepts local paths,
`file://` URIs, `s3://bucket/key` URIs, or an injected `pyarrow.fs.FileSystem`
with a native path. The reader uses the same abstraction. For example:

```python
mapper = UIPRMDMapper("s3://movemint-raw/ui-prmd", source_unit="cm")
paths = mapper.write_parquet("s3://movemint-silver/ui-prmd/run-001")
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
columns as XYZ degrees and uses `Ry(y) @ Rx(x) @ Rz(z)` with column vectors.
The multiplication convention is explicit in Parquet metadata; validate against
the original dataset visualization before treating this as calibrated ground
truth. The paper does not fully specify intrinsic/extrinsic rotation semantics.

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
stored in all three Parquet files alongside schema version 2.

## Matching YouTube / MediaPipe

Use **pose_world_landmarks**, which MediaPipe provides in metres relative to
the hips, as documented in the
[Pose Landmarker guide](https://ai.google.dev/edge/mediapipe/solutions/vision/pose_landmarker/python).
Convert them to schema dictionaries with IDs 0–32 and run the same
`normalize_world_landmarks` function from `coordinates.py`. Preserve real video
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

The local `Unsegmented` export contains complete multi-repetition sequences with
no supplied boundaries. `map_rep_annotations` therefore yields no rows for these
files; it does not invent ten equal-length repetitions. If official segmented
files are added, use `segmented=True`: each episode becomes its own recording,
with one full-interval repetition, index 0, and `correct=False` for `_inc` files.
Full and segmented sources are selected separately to avoid duplicating training
examples. Split by dataset-qualified participant ID across all episodes and
correct/incorrect variants.

Run checks with `python -m unittest discover -s a2/pipelines/tests -v`.
