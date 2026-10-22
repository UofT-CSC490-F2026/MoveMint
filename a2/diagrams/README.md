# Schema diagrams

- `data-schema.dbml`: silver layer (canonical MediaPipe-format Parquet tables)
- `gold_schema.dbml`: gold layer (per-rep training tables for sit-to-stand)

`gold_schema.dbml` has not been edited; the gold items below are suggestions for the
team. The silver items (section 3) were **adopted** in silver schema version 3, and
`data-schema.dbml` and the sample Parquet were updated to match.

The review was done against the silver Parquet actually produced in
`a2/data/sample-clean-data/ui_prmd` (Kinect, adapter `ui_prmd`) and
`a2/data/sample-clean-data/youtube` (MediaPipe, adapter `youtube_pose`).

## 1. Gold schema changes where gold conflicts with silver

These are places where `gold_schema.dbml` assumes something the silver schema or the
silver data doesn't provide.

| # | Conflict | Suggested change to gold | Why it's worth considering |
|---|---|---|---|
| G1 | `pelvis_rise_m` and `jerk_norm` are defined on the **hip-midpoint trajectory**, but silver `world_landmarks` are re-centred on the hip midpoint every frame (metadata `world_origin = per-frame measured hip midpoint (23,24)`, both adapters). The hip trajectory is always (0,0,0). | Define both on the **hip height above the ankle midpoint** (`ankle_mid_y` in hip-centred coordinates, y down). Update the notes for both columns. | As written, both features are always zero. Ankle-relative height captures the rise and stays comparable between Kinect and MediaPipe. **Workaround in use.** Silver v3 adds `hip_world_offset` (S9), but only Kinect fills it, so the ankle proxy stays the cross-source definition. |
| G2 | Exercise IDs differ: UI-PRMD silver writes `sit-to-stand`, YouTube silver and the gold DBML use `sit_to_stand`. | Keep `sit_to_stand` in gold; note in the gold DBML that `exercise_id` is the canonical registry ID, and store the original silver value in metadata. (Root fix is in silver, see S1.) | Joins on `exercise_id` silently drop a whole dataset when IDs differ. **Resolved in silver v3 (S1):** both adapters write `sit_to_stand`; the alias map is only needed for old v2 files. |
| G3 | The gold `RepAnnotation` stub omits `start_ms` / `end_ms`, but `GoldRepFeatures.rep_duration_ms` is defined as `end_ms - start_ms` from RepAnnotation. | Add `start_ms` and `end_ms` to the stub. | The stub should show every silver column gold depends on, so a silver change that breaks gold is visible on the diagram. |
| G4 | `GoldRepFeatures.rep_index` references `RepAnnotation.rep_index` on its own, but silver's key is `(recording_id, rep_index)`. | Use a composite ref `(recording_id, rep_index) > RepAnnotation.(recording_id, rep_index)`. | Every UI-PRMD segmented rep has `rep_index = 0`, so the single-column ref is meaningless. |
| G5 | `pose_model_version` is "pose extractor and joint mapping used in silver", but silver has no such column and the adapters write different metadata keys: Kinect has `sensor` + `landmark_mapping`; MediaPipe has `mediapipe_version` + `model_sha256` and no `sensor`. | Document the derivation in the gold note: `sensor\|landmark_mapping\|silver_v<n>` or `mediapipe_<ver>\|model_<sha[:8]>\|silver_v<n>`. Better, adopt S3 and copy one silver key. | Without a defined source, two runs can label the same extractor differently and reproducibility breaks. **Resolved in silver v3 (S3):** gold copies the required `pose_model_version` metadata key. |
| G6 | `detection_rate` is "fraction of frames with usable joints", but silver only has `pose_detected` per frame plus optional per-joint `visibility` (null for Kinect, 0–1 for MediaPipe). "Usable" isn't defined. | Name the required joints (11, 12, 23–28) and the visibility rule (present = finite and visibility null or ≥ 0.5) in the note or Parquet metadata. | Otherwise a Kinect detection rate and a MediaPipe one aren't comparable (YouTube has ~14% `pose_detected=False`; Kinect has none). The visibility rule is now defined in silver (S7); the required-joint set still belongs in the gold note. |
| G7 | Gold features assume a fixed joint set, but silver allows 1–33 joints per frame (Kinect gives 12, MediaPipe 33). | State in the gold note that features use only the 12 joints common to all sources (11–16, 23–28), selected by `joint_id`. | Prevents a future feature from silently depending on a MediaPipe-only joint (e.g. heel, foot index) that Kinect data will always have NULL. |
| G8 | `trunk_lean_max_deg` is measured against "the vertical axis", but silver world coordinates are camera-aligned (`coordinate_transform`: "no body rotation"), not gravity-aligned. | Document the assumption. Optionally estimate the vertical per recording (e.g. standing shoulder→ankle direction in the first frames) and store the method in metadata. | Camera tilt shifts every lean value by a constant, which looks like a difference between participants. |
| G9 | `time_to_peak_extension_frac` assumes a rep goes seated → standing. Silver UI-PRMD reps **start and end standing**, so peak extension is usually at frame 0 or the last frame. | Use `time_to_peak_flexion_frac` (time to deepest knee bend), or split the rep into sit-down and stand-up phases. | As written the feature is nearly constant (0 or 1). **Pipeline computes it as specified**; flexion is available as an internal helper. |
| G10 | `GoldParticipantSplit` has no `source_dataset`, and `SplitRole` has no role for a silver dataset that can't be trained on (YouTube silver is all `correct=True`). | Add `source_dataset`, and an `external_test` role (or document that single-class datasets go to `test`). | Lets you report cross-sensor results separately and keeps a one-class set out of training. |
| G11 | YouTube silver `participant_id` is per video (`youtube:unknown:<video_id>`; metadata says "identity not verified"). Gold splits by participant assume the ID is a person. | Note in the gold schema that participant identity isn't verified for web video. Merge IDs when a reviewer confirms two videos are the same person. | The split is only leak-free if participant IDs really identify people. |

## 2. Gold schema changes (internal to gold)

| # | Issue | Suggested change | Why it's worth considering |
|---|---|---|---|
| G12 | `GoldRepPrediction` PK is `(run_id, recording_id, rep_index)` with no `model_name`, and no `feature_set_version`, `split_version` or `gold_run_id`. | Add those columns (or link a `ModelRun` table). Add `model_name` to the PK or document one model per `run_id`. | Comparing models in one run would collide on the PK, and a prediction can't be reproduced. |
| G13 | `GoldRepBaseline` `participant_median_all_reps` uses every rep, and half of each UI-PRMD participant's reps are deliberately incorrect. | Keep as the label-free MVP method but document the contamination. Prefer `first_n_reps` or a physio-set calibration in deployment. | A half-incorrect baseline blurs the relative features. |
| G14 | Knee has `min`, `max`, `rom`; hip has only `min`, `rom`. | Add `hip_angle_max_deg`, or drop `knee_angle_max_deg`. | Consistency; hip extension at the top is a common form cue. |
| G15 | `GoldRepPrediction.eval_role` is a free string, while `split_role` is an enum. | Add an `EvalRole` enum (`cv_validation`, `test`). | Prevents typos silently dropping rows from metric queries. |
| G16 | `GoldRepSequence` has no `is_usable` / `exclusion_reason` / `gold_run_id`, and the channel list is only "for example 7". | Add the quality and versioning columns and fix the channel list in a versioned constant. | Sequence models should filter and reproduce like the tabular ones. |
| G17 | `GoldParticipantSplit.created_at` is a bare `timestamp`. | Specify UTC (`timestamp(us, UTC)` in Arrow). | Avoids timezone ambiguity between machines. **Pipeline writes UTC.** |

## 3. Silver improvements (adopted in silver schema v3)

The team agreed to these so that every source looks the same to gold and models, and
a new adapter plugs in without gold or model changes. The **Status** line under each
row says what was implemented. The contract is summarised in `a2/pipelines/README.md`
("Silver contract").

| # | Issue in silver | Suggested change | Why it's worth considering |
|---|---|---|---|
| S1 | Adapters hard-code different exercise IDs (`sit-to-stand` in UI-PRMD, `sit_to_stand` in YouTube), even though `Recording.exercise_id` references the `Exercise` registry. | Change the UI-PRMD adapter to `sit_to_stand`, and have every adapter take IDs from one shared constant / the Postgres registry. Validate on write. | Removes G2's alias map and stops the next adapter from inventing a third spelling. |
| | ↳ Status | **Done:** UI-PRMD default is `sit_to_stand`; `EXERCISE_IDS` in `shared/schema.py` is enforced by every mapper by default. | |
| S2 | `PoseFrame` note says "one row per original frame **per model version**" and "re-extraction produces distinct frame keys", but the PK is `(recording_id, frame_index)` and there's no model-version column. | Add a `pose_model_version` (or `extraction_id`) column and include it in the PoseFrame PK, or state that each extraction writes a separate dataset folder. | As written, two extractions of the same video would collide on the PK. |
| | ↳ Status | **Done (simplest form):** no new column or PK change. One pose extraction per dataset folder, named by the required `pose_model_version` metadata key (S3). Why it matters: re-running a newer pose model on the same video gives different landmarks; without the version you can't tell which features came from which model, and the two extractions would collide on `(recording_id, frame_index)`. | |
| S3 | Provenance metadata keys differ by adapter: Kinect writes `sensor`, `landmark_mapping`; MediaPipe writes `mediapipe_version`, `model_sha256` and no `sensor`. | Define a required common key set for all adapters, e.g. `sensor` (`kinect_brekel`, `mediapipe_pose`), `pose_model_version`, `landmark_mapping`, plus optional extras. Validate in `shared/schema.py`. | Gold (G5) currently needs a branch per adapter; a common key means new datasets need no gold change. |
| | ↳ Status | **Done:** `REQUIRED_METADATA_KEYS` (`source_dataset`, `sensor`, `pose_model_version`, `landmark_mapping`, `world_origin`, `timestamp_source`, `segmentation`) checked by `validate_metadata` on every write. | |
| S4 | YouTube `frame_index` is **clip-local** (metadata `frame_mapping`: `source_frame = local frame_index + source_first_frame`), but the DBML says `frame_index` is the "original zero-based frame index". | Either update the DBML note to allow clip-local indices when a recording is a clip, or add `source_start_ms` / `source_first_frame` columns to `Recording` instead of burying them in JSON metadata. | Anyone mapping a rep back to the original video (for review or a demo) needs the offset, and JSON-in-metadata is easy to miss. |
| | ↳ Status | **Done (accepted as is):** clip-local `frame_index` is allowed; the DBML note now says so. Offsets stay in `clip_sources` / `frame_mapping` metadata. | |
| S5 | Reviewer status for YouTube reps (`reviewed`) lives only in the manifest; silver `RepAnnotation` has `correct` but no review/label-source field. | Add `label_source` (e.g. `dataset`, `manual_review`, `auto`) and optionally `reviewed` to `RepAnnotation`. | Lets gold filter to trusted labels and lets future auto-segmented reps coexist with dataset labels. |
| | ↳ Status | **Done:** `label_source` (`dataset` \| `manual_review`, required) and `reviewed` (nullable; required for `manual_review`). UI-PRMD = `dataset`/null, YouTube = `manual_review`/true. | |
| S6 | Kinect `timestamp_ms` is synthetic (`round(frame*1000/30)`), MediaPipe uses real PTS — the difference is only in free-text metadata. | Add a machine-readable metadata key, e.g. `timestamp_source = derived_fixed_rate \| source_pts`, and `nominal_fps`. | Gold resamples when frame intervals are uneven; knowing the source lets it validate rather than guess. |
| | ↳ Status | **Done:** `timestamp_source` (`derived_fixed_rate` \| `source_pts`) plus `nominal_fps` when derived. | |
| S7 | `LandmarkStruct.visibility` is null for Kinect and 0–1 for MediaPipe, with no documented threshold or meaning of null. | Document in the DBML that null = "sensor gives no confidence; treat as present", and record the recommended threshold (0.5) in a shared constant. | Every consumer otherwise has to reinvent the "is this joint present" rule (G6). |
| | ↳ Status | **Done:** documented in the DBML; `MIN_VISIBILITY = 0.5` in `shared/schema.py`. | |
| S8 | `RepAnnotation` has no way to express "rep not segmented yet" — the unsegmented UI-PRMD run simply has 0 rows. | Add a `segmentation` metadata key (`dataset_segmented`, `manual`, `none`) on the dataset. | Gold can skip unsegmented datasets with a clear reason instead of inferring from an empty table. |
| | ↳ Status | **Done:** `segmentation` metadata key (`dataset_segmented` \| `manual_review` \| `none`). | |
| S9 | `world_landmarks` are hip-centred per frame, which discards global hip motion (the root cause of G1). | Optionally add a `hip_world_offset` struct (hip midpoint in sensor/camera coordinates) per PoseFrame, where the sensor provides it. | Would let gold measure true pelvis rise and trajectory smoothness instead of the ankle-relative proxy. |
| | ↳ Status | **Done:** `PoseFrame.hip_world_offset` struct. Filled for UI-PRMD; null for MediaPipe, which doesn't provide a metric global hip position. | |

## Data notes (not schema issues)

- `a2/data/clean-new-run/ui_prmd` (unsegmented) has no rep annotations. It holds the
  same reps as the segmented set, so gold v1 doesn't use it. It could later be used to
  check an automatic rep counter (each recording has about 10 reps).
- 10 healthy subjects with deliberately performed incorrect reps don't show how well
  the model works for older adults.
