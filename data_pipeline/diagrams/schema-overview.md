# Schema overview

Simplified, plain-language views of the two data layers. They show what each table
represents and how tables relate, with only the key fields. For every column, type and
rule, see the full diagrams (`data-schema.svg`, `gold-schema.svg`) generated from the DBML
specs, which remain the source of truth. Regenerate with `./render.sh`.

## Silver: standard pose data

Every data source (clinical sensor data, exercise videos, future datasets) is stored in
this one shape.

```mermaid
%%{init: {"er": {"layoutDirection": "LR"}}}%%
erDiagram
  DATASET ||--o{ RECORDING : "contains"
  EXERCISE ||--o{ RECORDING : "is performed in"
  RECORDING ||--|{ POSE_FRAME : "is split into frames"
  RECORDING ||--o{ REP : "is split into reps"
  POSE_FRAME ||--o{ BODY_POINT : "lists up to 33"
  JOINT ||--o{ BODY_POINT : "names"

  DATASET {
    text name "one folder per source"
    text sensor "Kinect or MediaPipe"
    text pose_model "exact pose estimator version"
    text timestamps "real or calculated"
    text rep_marking "dataset, reviewer, automatic or none"
  }
  EXERCISE {
    text exercise_id "e.g. sit_to_stand"
  }
  RECORDING {
    text recording "one person doing one exercise"
    text participant "pseudonymous person ID"
    text camera_view "front, oblique or side"
    number length "frames and milliseconds"
  }
  POSE_FRAME {
    number frame "position in the recording"
    number time_ms "time since start"
    yesno pose_found "false = no body detected"
    list body_points_3d "metres, centred on hips"
    list body_points_2d "position in the image"
  }
  BODY_POINT {
    number joint "which body point"
    number xyz "position"
    number visibility "how sure the joint is visible"
  }
  JOINT {
    number joint_id "0 to 32"
    text name "e.g. left_knee"
  }
  REP {
    number rep "order within the recording"
    number start_end "frames and milliseconds"
    yesno correct "the label to predict"
    text label_source "dataset, reviewer or video-level"
  }
```

| Table | One row is | Notes |
|---|---|---|
| Dataset | one source folder | Stored as file metadata, not a table. Tells later stages which sensor and pose model made the data and how reps were marked |
| Recording | one person doing one exercise | Video clips, or one clinical sensor file |
| Pose frame | one moment in a recording | Kept even when no body is found, with empty positions, so timing stays intact |
| Body point | one joint in one frame | Stored inside the pose frame. Sources without a joint leave it out instead of guessing |
| Rep | one repetition | Start and end, and whether it was done correctly. The label comes from the dataset, a reviewer, or (video-level) the reviewed label of the clip an automatically found rep sits in. App sessions have no labels, so they have no rows here |
| Exercise, Joint | lookup lists | Planned for a Postgres registry (no database exists yet); today the IDs are constants in `data_pipeline/shared/schema.py`, and pose data only keeps the IDs |

## App upload: what the browser sends

The app's ingestion schema. Each webcam session is posted as one JSON file
(`payload_version: "1"`), stored as received, then converted into the silver tables above.
Only body points are sent; video never leaves the device.

| Field | What it holds |
|---|---|
| `payload_version` | Contract version, `"1"` |
| `session_id` | Unique session ID |
| `participant_id` | Pseudonymous person ID, no personal details (stored as `frontend:<id>`) |
| `exercise_id` | e.g. `sit_to_stand` |
| `captured_at` | Start time, with timezone |
| `camera_view` | front, oblique, side, or empty |
| `calibration` | Start and end of the 3 s standing-still window, or empty |
| `client` | MediaPipe version and model, number of poses requested, video size, browser |
| `frames` | Per frame: time since start, number of people found, 33 image and 33 world body points (x, y, z, visibility, presence), empty when not exactly one person was found |

The full contract is in `data_pipeline/README.md` ("Frontend sessions").

## Gold: training data

Gold turns each silver rep into one row of measurements, and adds the information
needed to train and evaluate fairly.

```mermaid
%%{init: {"er": {"layoutDirection": "LR"}}}%%
erDiagram
  SILVER_REP ||--o| REP_MEASUREMENTS : "measured as"
  SILVER_REP ||--o{ PRACTICE_MISTAKE : "correct reps altered into"
  PARTICIPANT ||--o{ REP_MEASUREMENTS : "performed"
  PARTICIPANT ||--o| PERSONAL_BASELINE : "has"
  PARTICIPANT ||--|| TRAIN_TEST_ROLE : "is assigned"
  REP_MEASUREMENTS ||--o{ PREDICTION : "is scored by each model"
  MODEL ||--o{ PREDICTION : "produced"
  APP_SESSION ||--|| SESSION_CALIBRATION : "is checked by"
  APP_SESSION ||--o{ SESSION_REP_MEASUREMENTS : "is split into reps"
  PARTICIPANT ||--o{ APP_SESSION : "records"
  PERSONAL_BASELINE ||--o{ SESSION_REP_MEASUREMENTS : "is the reference for"

  SILVER_REP {
    text rep "from silver"
    yesno correct "label"
  }
  PARTICIPANT {
    text participant "one person, per dataset"
  }
  REP_MEASUREMENTS {
    number angles "knee and hip angles, range"
    number trunk_lean "how far forward"
    number speed_timing "duration, rise time, velocity"
    number symmetry "left vs right knee"
    number vs_baseline "same values relative to the person"
    yesno usable "enough of the body seen"
    yesno correct "label copied from silver"
  }
  PERSONAL_BASELINE {
    number typical_values "from the person's first 3 usable reps"
    text note "never uses the labels; training uses other correct reps instead"
  }
  TRAIN_TEST_ROLE {
    text role "training or test"
    number fold "which round the person is left out"
  }
  PRACTICE_MISTAKE {
    text status "PLANNED, not generated yet"
    text mistake "too shallow, too fast, lean, asymmetry"
    text note "training only, never scored"
  }
  PREDICTION {
    text model "rules, logistic regression, LightGBM, person distance"
    number probability "chance the rep is correct"
    text used_for "cross-validation or final test"
  }
  MODEL {
    text model_id "timestamp, model and feature set"
    text status "candidate, registered or rejected"
    text gold_run "training data it was built from"
    number metrics "CV and test results, gate result"
    number threshold "cut-off for flagging a rep"
  }
  APP_SESSION {
    text recording "one webcam session (silver recording)"
  }
  SESSION_CALIBRATION {
    text status "ok, or the first failed check"
    number camera_tilt "degrees, corrected when ok"
    number frames_rejected "upside-down tracker glitches"
  }
  SESSION_REP_MEASUREMENTS {
    number measurements "same columns as rep measurements"
    number start_end "rep boundaries, found automatically"
    text segmentation_method "how the rep was found"
    text calibration_status "copied from the session"
    text note "no label: the model supplies it"
  }
```

| Table | One row is | Why it exists |
|---|---|---|
| Rep measurements | one rep | What the models learn from. Unusable reps stay, marked with the reason |
| Personal baseline | one person and exercise | Older adults move slower and less deeply than young adults; comparing a rep with the person's own normal removes that gap. Gold uses the person's first 3 usable reps. Training replaces it with up to 3 *other* correct reps of the same person, same camera view first (`correct_loo` in `a2-final:a2/models/reference.py`), because a "first 3" set can include incorrect reps. In the app it is the user's first 3 usable reps across sessions |
| Train/test role | one person | Every rep of a person is on the same side, so test results reflect people the model has never seen |
| Practice mistake | one altered rep | **Planned, not generated yet.** Made from correct reps by exaggerating a mistake, because real mistakes from older adults are scarce. Used for training only |
| Prediction | one rep, one model run | Model output kept so accuracy can be reported per person |
| Model | one saved model | Files in `a2-final:a2/models/registry/` (`model.joblib`, `model_card.json`, `export.json`), not a DBML table. A model is registered only if it passes the gate against the frozen baseline |
| Session calibration | one app session | Checks the camera setup from 3 s of standing still and corrects camera tilt; a failed check tells the app to ask the user to adjust the camera |
| Session rep measurements | one automatically found app rep | The model's input for app sessions: same measurements as training, no label |

The app-session tables (`GoldSessionCalibration`, `GoldSessionRepFeatures`, proposal G32) are
written only by the app pipeline (`data_pipeline/frontend.py`) and never read by training.
A sequence table for future deep-learning models is defined in the DBML but is optional and
not shown here.
