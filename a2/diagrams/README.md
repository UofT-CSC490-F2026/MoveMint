# Schema diagrams

- `data-schema.dbml`: silver layer (canonical MediaPipe-format Parquet tables)
- `gold_schema.dbml`: gold layer (per-rep training tables for sit-to-stand)

## Gold schema review: suggested changes

These are problems found when checking `gold_schema.dbml` against the silver data
actually produced in `a2/data/sample-clean-data/ui_prmd`. The gold pipeline
implements the workaround listed for each item. The DBML itself hasn't been changed;
that's a decision for the team.

| # | Issue | Suggested change | Why it's worth considering |
|---|---|---|---|
| 1 | `pelvis_rise_m` and `jerk_norm` are defined on the **hip-midpoint trajectory**, but silver `world_landmarks` are re-centred on the hip midpoint every frame (MediaPipe world coordinates do the same). The hip trajectory is always (0,0,0). | Define both on the **hip height above the ankle midpoint** (`ankle_mid_y` in hip-centred coordinates, y down). Update the notes for both columns. | As written, both features are always zero and add nothing to the model. Ankle-relative height captures the rise and stays comparable between Kinect and MediaPipe. |
| 2 | The adapters disagree: UI-PRMD silver writes `sit-to-stand`, while YouTube silver and the gold DBML use `sit_to_stand`. | Fix `sit_to_stand` in the UI-PRMD adapter, ideally taken from the Postgres `Exercise` registry. Until then, gold canonicalizes through an alias map. | Joins and filters on `exercise_id` silently drop a whole dataset when the IDs differ. |
| 12 | `GoldParticipantSplit` has no `source_dataset`, and `SplitRole` has no role for a dataset that can't be trained on, such as the all-correct YouTube clips. | Add `source_dataset`, and an `external_test` role (or document that single-class datasets go to `test`). | Lets you report cross-sensor results separately, and keeps a one-class set out of the training pool. |
| 13 | A YouTube `participant_id` is per video (`youtube:unknown:<video_id>`). The same person could appear in two videos. | Note in the schema that participant identity isn't verified for web video. Merge IDs when a reviewer confirms they're the same person. | The split is only leak-free if participant IDs really identify people. |
| 3 | `GoldRepFeatures.rep_index` references `RepAnnotation.rep_index` on its own. | Use a composite reference `(recording_id, rep_index) > RepAnnotation.(recording_id, rep_index)`. DBML supports composite refs. | `rep_index` only identifies a rep within its recording. A single-column ref is ambiguous (every segmented rep has `rep_index = 0`). |
| 4 | `GoldRepPrediction` has PK `(run_id, recording_id, rep_index)` but no `model_name` in the key, and no `feature_set_version`, `split_version` or `gold_run_id` columns. | Add `feature_set_version`, `split_version` and `gold_run_id` (or a link to a `ModelRun` table). Either add `model_name` to the PK or document one model per `run_id`. | Comparing several models in one run would collide on the PK, and you can't reproduce a prediction without knowing the features and split it came from. |
| 5 | `time_to_peak_extension_frac` assumes a rep runs from seated to standing. UI-PRMD episodes **start and end standing**, so peak extension is usually at frame 0 or the last frame. | Use `time_to_peak_flexion_frac` (time to deepest knee bend), or split the rep into a sit-down phase and a stand-up phase. | As written, the feature is nearly constant (0 or 1) for this data and carries little signal. Peak flexion marks the actual turnaround. |
| 6 | `trunk_lean_max_deg` is measured against "the vertical axis", but world coordinates are camera-aligned, not gravity-aligned (Kinect tilt; MediaPipe world y is only roughly vertical). | Document the assumption. Optionally estimate the vertical per recording (for example from the standing shoulder→ankle direction in the first frames) and store the method in metadata. | Camera tilt shifts every lean value by the same offset, which looks like a difference between participants. |
| 7 | `GoldRepBaseline` `participant_median_all_reps` uses every rep, and in UI-PRMD half of each participant's reps are deliberately incorrect. | Keep it as the label-free MVP method, but document the contamination. Prefer `first_n_reps` or a physio-set calibration in deployment. | A baseline that is half incorrect reps makes the relative features less sharp. In real use the calibration set should be known-good reps. |
| 8 | Knee has `min`, `max` and `rom`; hip has only `min` and `rom`. | Add `hip_angle_max_deg`, or drop `knee_angle_max_deg`, so the two are consistent. | Consistent features are easier to read and compare, and hip extension at the top of the rep is a common form cue. |
| 9 | `detection_rate` is "fraction of frames with usable joints", but the joints aren't named. | Name the required set (pipeline uses shoulders, hips, knees, ankles: IDs 11, 12, 23–28) in the note or in Parquet metadata. | Without a fixed definition, a detection rate from MediaPipe and one from Kinect aren't comparable. |
| 10 | `GoldRepPrediction.eval_role` is a free string, while `split_role` is an enum. | Add an `EvalRole` enum (`cv_validation`, `test`). | Prevents typos that would silently drop rows from metric queries. |
| 11 | `GoldRepSequence` has no `is_usable` / `exclusion_reason` / `gold_run_id`, and the channel list is only "for example 7". | Add the quality and versioning columns and fix the channel list in a versioned constant. | The sequence models should filter and reproduce the same way the tabular ones do. |

## Data notes (not schema issues)

- `a2/data/clean-new-run/ui_prmd` (unsegmented) has no rep annotations. It holds the
  same reps as the segmented set, so gold v1 doesn't use it. It could later be used to
  check an automatic rep counter (each recording has about 10 reps).
- 10 healthy subjects with deliberately performed incorrect reps don't show how well
  the model works for older adults.
