# Schema diagrams

- `data-schema.dbml`: silver layer (canonical MediaPipe-format Parquet tables)
- `gold_schema.dbml`: gold layer (per-rep training tables for sit-to-stand)

This file tracks schema suggestions for the team. Section 1 lists everything **adopted**
(both DBMLs and the pipelines match), including the Phase 2 senior-webcam changes (G25–G31).
New proposals go in section 2 and need team approval before a DBML changes.
This is still the first version of the project, so adopted changes were made in place,
without version bumps.

The review was done against the silver Parquet in `a2/data/sample-clean-data/ui_prmd`
(Kinect, adapter `ui_prmd`) and `a2/data/sample-clean-data/youtube` (MediaPipe, adapter
`youtube_pose`).

## 1. Adopted

### Silver (`data-schema.dbml`)

| # | Change | Why |
|---|---|---|
| S1 | Every adapter writes the canonical `exercise_id` `sit_to_stand` (`EXERCISE_IDS`, checked on write). | Different spellings silently dropped whole datasets from joins. |
| S2 | One pose extraction per dataset folder, named by the `pose_model_version` metadata key (no new column). | Two extractions of one video would collide on `(recording_id, frame_index)`, and you couldn't tell which model made which features. |
| S3 | Required metadata keys for every adapter: `source_dataset`, `sensor`, `pose_model_version`, `landmark_mapping`, `world_origin`, `timestamp_source`, `segmentation`. | Gold reads one common set of keys, so a new dataset needs no gold change. |
| S4 | Clip-local `frame_index` is allowed; offsets to the original video stay in `clip_sources` / `frame_mapping` metadata. | YouTube recordings are clips of longer videos. |
| S5 | `RepAnnotation.label_source` (`dataset` \| `manual_review`) and `reviewed`. | Gold can filter to trusted labels. |
| S6 | `timestamp_source` (`derived_fixed_rate` \| `source_pts`), plus `nominal_fps` for derived timestamps. | Gold knows whether frame times are real or synthetic. |
| S7 | Null `visibility` = "sensor gives no confidence; treat as present"; `MIN_VISIBILITY = 0.5`. | One shared "is this joint present" rule. |
| S8 | `segmentation` metadata (`dataset_segmented` \| `manual_review` \| `none`). | Gold skips unsegmented datasets with a clear reason. |
| S9 | `PoseFrame.hip_world_offset` (Kinect only; null for MediaPipe). | Keeps the true hip movement where the sensor has it. |

### Gold (`gold_schema.dbml`)

| # | Change | Why |
|---|---|---|
| G1 | `pelvis_rise_m` and `jerk_norm` use **hip height above the ankle midpoint**. | World landmarks are hip-centred every frame, so the hip trajectory is always zero. MediaPipe has no global hip position, so this is the cross-source definition. |
| G2 | `exercise_id` note: the canonical `EXERCISE_IDS` value. | Matches S1. |
| G3 | Silver stubs list every column gold reads (`RepAnnotation` times and labels; a `PoseFrame` stub). | A silver change that breaks gold shows up on the diagram. |
| G4 | Composite refs `(recording_id, rep_index)` from features, sequences and predictions. | `rep_index` restarts at 0 in each recording (every UI-PRMD rep is 0). |
| G5 | `pose_model_version` = silver metadata `pose_model_version` + `\|silver_v<schema_version>`. | One defined source; no per-adapter branch. |
| G6 | `detection_rate` names the required joints (11, 12, 23–28) and the visibility rule. | Kinect and MediaPipe rates become comparable. |
| G7 | Features use only the 12 joints common to all sources (11–16, 23–28), by `joint_id`. | No feature can depend on a MediaPipe-only joint. |
| G8 | `trunk_lean_max_deg` is measured against the camera vertical; webcam tilt is documented, not corrected. | Laptop camera tilt adds a constant offset. |
| G9 | `time_to_peak_flexion_frac` replaced peak extension (later replaced by G26). | UI-PRMD reps start and end standing, so peak extension was always at 0 or 1. |
| G10 | `GoldParticipantSplit.source_dataset`; single-class datasets go entirely to `test`. | Per-dataset reporting, and a one-class set stays out of training. |
| G11 | Note that web-video participant identity isn't verified (one video = one participant until merged). | Splits are leak-free only if IDs identify people. |
| G12 | `GoldRepPrediction` gets `feature_set_version`, `split_version`, `gold_run_id`; one model per `run_id`. | Comparing models can't collide on the PK, and predictions can be reproduced. |
| G13 | Baseline contamination documented (the all-reps median was later replaced by `first_n_reps`, G28). | Half of each UI-PRMD participant's reps are deliberately incorrect. |
| G14 | `hip_angle_max_deg` added. | Symmetry with knee; hip extension at the top is a form cue. |
| G15 | `EvalRole` enum (`cv_validation`, `test`). | Typos can't silently drop rows from metrics. |
| G16 | `GoldRepSequence` gets `is_usable`, `exclusion_reason`, `gold_run_id`; channel list tied to the feature set. | Sequence models filter and reproduce like the tabular ones. |
| G17 | `created_at` is UTC. | No timezone ambiguity. |
| G19 | `label_source` and `label_reviewed` copied onto `GoldRepFeatures`. | Train or evaluate on reviewed labels without re-reading silver. |
| G20 | `sensor` on `GoldRepFeatures`; `timestamp_source` and resampled counts in run metadata. | Domain-shift reports group by sensor. |
| G21 | Datasets with `segmentation = none` are skipped and listed in run metadata. | It's visible why a dataset contributed 0 rows. |
| G22 | `knee_rom_pct_of_baseline` renamed `knee_rom_ratio_to_baseline`. | It's a ratio (~1.0), not a percentage. |
| G23 | `was_resampled` per rep. | Shows which reps had uneven frame times put on a uniform grid. |
| G24 | Quality-rule order `too_short`, `missing_joint`, `low_detection_rate`. | A joint missing everywhere also zeroes the detection rate, so the more specific reason is checked first. |

### Phase 2: senior webcam data (silver + gold)

| # | Change | Where | Why |
|---|---|---|---|
| G25 | `camera_view` (`side`, `oblique`, `front`): reviewer-supplied in the YouTube manifest, set to `front` by the UI-PRMD adapter (measured yaw 0–11°) → silver `Recording` → `GoldRepFeatures`. The adapter cross-checks the reviewer's value against the hip-line yaw and warns on disagreement | silver + gold | One model is trained on all views pooled, but metrics are reported per view. Lean is noisy from the front and asymmetry from the side, so per-view results show where it breaks. |
| G26 | Replace `time_to_peak_flexion_frac` with `rise_duration_ms`, `rise_frac`, `start_posture` | gold | UI-PRMD reps start standing and YouTube reps start seated, so the old timing feature measures different phases. |
| G27 | Reviewer-supplied clip-level `correct` / `status` in the manifest; silver `segmentation = "auto"`; `RepAnnotation.label_source = "video_level"` | silver | Reps from automatic segmentation inherit one reviewed label per video, and this keeps that visible. |
| G28 | Person-normalized features (`knee_peak_velocity_norm`, `knee_rom_pct_of_person_max`, `trunk_lean_delta_deg`, `knee_asymmetry_delta_deg`) and `baseline_method = "first_n_reps"` (first 3 usable reps); `knee_rom_pct_of_person_max` is a true percentage (×100) | gold | Removes age and pace offsets between populations; matches the app's calibration step. |
| G29 | `label_source = "synthetic"` and `synthetic_mistake` (`too_shallow`, `too_fast`, `trunk_lean`, `asymmetry`) for augmented reps, in the training-only table `GoldSyntheticRepFeatures` (schema only until Step 12), not in `GoldRepFeatures` | gold | Synthetic rows must never mix into evaluation tables or be mistaken for real reps. |
| G30 | Reviewer-supplied manifest `target_person` hint (`position` or `box`) and `roi` per clip (existing field); metadata `person_selection` describes the rule | silver (manifest) | Senior videos often show an instructor plus a participant. The target is the person seated at the start who stands up; a hint removes ambiguity, and split-screen panels become separate recordings. |
| G31 | `GoldRepFeatures.signal_leg` (`both`, `left`, `right`) and a rule: when one leg is hidden (side view), knee and hip features use the visible leg, asymmetry is NULL, and the hidden leg doesn't lower `detection_rate` | gold | In a pure side view MediaPipe can't see the far leg (`ITv-_BkcrD0_side`: far knee missing in 239/240 frames), so two-leg features make every side-view rep unusable. |

What's implemented now vs. later (`a2/CLAUDE.md` Phase 2): all columns, allowed values and validation
are in place and filled by the pipelines. The algorithms that will *use* some of them come later:
person tracking with `target_person` (Step 8), automatic segmentation writing `auto` / `video_level`
(Step 10), and generating `GoldSyntheticRepFeatures` rows (Step 12).

### Inference gold: unlabeled app sessions (G32)

| # | Change | Where | Why |
|---|---|---|---|
| G32 | Two new tables, written only by `a2/pipelines/frontend.py`: `GoldSessionRepFeatures` (one row per auto-segmented rep: every `GoldRepFeatures` feature column with the same name, type and formula, **no** label columns, plus rep boundaries, `segmentation_method`, `calibration_status`, `camera_tilt_deg`) and `GoldSessionCalibration` (one row per session: setup checks, measured tilt and the applied rotation, segment lengths, standing knee angle, flipped frames rejected). `GoldRepBaseline` is reused unchanged for `frontend:` participants. | gold | App sessions have no labels; the model supplies the answer, and its output goes to predictions. Identical feature columns let a trained model read the table unchanged. Rep boundaries live on the row because silver `RepAnnotation` requires a label. The training tables are not changed, and frontend silver (`segmentation = none`) is skipped by the training gold job. See T1 for the known measurement differences. |

**Declined:** G18 (a Kinect-only `pelvis_rise_world_m` from `hip_world_offset`). Deployment is
MediaPipe, which can't compute it, so it would add complexity without helping the shipped model.

## 2. Open items

### T1: align training data with the app's processing (deferred)

The training tables and the app tables share feature columns, but two steps run only on app data.
Until training data goes through the same steps, model scores on app sessions are provisional,
especially for trunk lean and rep timing.

| # | Mismatch | Affects | Fix to do later |
|---|---|---|---|
| T1a | **Tilt correction.** App sessions are rotated so "up" is gravity (from the standing calibration). UI-PRMD and YouTube use camera axes, so their lean includes each camera's tilt (the demo sessions measured 15-17 deg). | `trunk_lean_max_deg`, `pelvis_rise_m`, and their baseline deltas | Estimate tilt for training recordings from their standing frames and apply the same rotation, or switch tilt correction off for app data until then. Compare lean before and after. |
| T1b | **Rep boundaries.** Training reps are hand- or dataset-segmented and include some hold time. App reps are auto-segmented edge-to-edge (`auto_knee_hysteresis_v1`), so they exclude holds. | `rep_duration_ms`, `rise_frac`, `jerk_norm`, `knee_peak_velocity_norm`, `rep_duration_ratio_to_baseline` | Run the same segmenter on the training recordings (`a2/CLAUDE.md` Step 10), check counts against the hand counts, and compare feature distributions. |

Not a mismatch: the flipped-frame filter runs only on app data, but YouTube training silver has no such frames (0 of 6,962).

## Data notes (not schema issues)

- `a2/data/clean-new-run/ui_prmd` (unsegmented) has no rep annotations. It holds the same
  reps as the segmented set, so gold doesn't use it. It can check the automatic rep counter
  (each recording has about 10 reps).
- 10 healthy young subjects with deliberately performed incorrect reps don't show how well the
  model works for older adults. UI-PRMD is still used for which features separate correct from
  incorrect, how large mistakes are, and as the only real-mistake test (`a2/CLAUDE.md` Step 13).
- YouTube reps are seated → standing → seated (knee ~100° → ~163° → ~100°); UI-PRMD reps are
  standing → seated → standing. See G26.
- **Fixed:** `ITv-_BkcrD0` was one 0–43 s clip mixing title cards, a leg close-up, a split-screen
  section and a different exercise (45% detected). It's now two clips covering only the split-screen
  section (13.1–26.2 s): `ITv-_BkcrD0_front` (`roi` left of x = 0.32) and `ITv-_BkcrD0_side` (right of
  0.335), both with the same `participant_id`. Both are 100% detected. `6ZewaAumizY_01` was trimmed to the sit-to-stand
  set (6:55.4–8:04.0); it had included two other exercises and a title card.
- **Fixed:** UI-PRMD silver leg landmarks were wrong when seated (ankles above the hips, legs
  crossed) because forward kinematics composed rotations as `Ry @ Rx @ Rz`. Silver now uses the
  BVH ZXY order `Rz @ Rx @ Ry`: 0 crossed-leg frames, and the hip-above-ankle rise (~42 cm)
  matches `hip_world_offset` (~41 cm). The ~0.5% of frames that still have one ankle near hip
  height are all in deliberately incorrect (`_inc`) reps. Gold runs built before the fix should
  be deleted.
