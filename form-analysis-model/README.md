# Form analysis models

This folder holds MoveMint's per-repetition form classifiers, the code that trains
and evaluates them, the saved artifacts, and the optional LLM feedback layer. Each
classifier compares one repetition with the median of the same person's three
approved reference repetitions and answers **correct / incorrect**. Spoken cues come
from the rule-based checks in [`form-analysis-heuristic`](../form-analysis-heuristic/README.md)
in the default heuristic feedback mode, or from the LLM layer below in `llm` mode.

## What the app runs today

| Exercise | Artifact | Loaded through | Training |
|---|---|---|---|
| Sit-to-stand | `artifacts/kinecal-v4` | `DEFAULT_MODEL_PATH` in `form_analysis/paths.py` (override with `FORM_MODEL_PATH`) | `train.py` (local) |
| Shoulder abduction | `artifacts/shoulder-abduction-cloud-v3` | `exercise_models.json` (override with `FORM_EXERCISE_MODEL_REGISTRY`) | cloud run `train-shoulder-abduction-006` |
| Side leg raise | `artifacts/rehab24-side-leg-abduction-cloud-s2` | `exercise_models.json` | cloud run `train-rehab24-side-leg-raise-s2-001` |

The published API image pins the same three files (`infra/envs/prod/api.auto.tfvars`).
A new sit-to-stand model is tried locally through `DEFAULT_MODEL_PATH` first and reaches
production only through `publish_api_image.py --model`. Shoulder and side-leg models are
promoted by the cloud workflow (`infra/WORKFLOW.md`, "Shoulder abduction and side leg
raise: cloud training"), which updates `exercise_models.json`.

All other folders under `artifacts/` are earlier or experimental models, listed under
[Other saved artifacts](#other-saved-artifacts). The app never loads them unless you
point `FORM_MODEL_PATH` or the registry at them.

## Setup and tests

Python 3.11 or 3.12, from the repository root. PowerShell:

```powershell
python -m venv form-analysis-model/.venv
form-analysis-model/.venv/Scripts/python.exe -m pip install -r form-analysis-model/requirements.txt pytest
form-analysis-model/.venv/Scripts/python.exe -m pytest form-analysis-model/tests form-analysis-heuristic/tests -q
```

On macOS/Linux replace `.venv/Scripts/python.exe` with `.venv/bin/python`. Use pytest,
as CI does (`.github/workflows`): several test files are pytest-only, and
`unittest discover` silently skips them. `requirements.txt` pins the training stack
(scikit-learn 1.6.1, PyArrow 19.0.1); saved artifacts record the versions they were
built with, and joblib files should be loaded with matching versions. The pipeline
packages (`data_pipeline`, video extraction, AWS tooling) have their own requirements;
avoid mixing the two environments when reproducing a saved artifact.

## Sit-to-stand model (kinecal-v4)

A logistic regression on seven inputs, each relative to the person's three reference reps:

- the five form features (`FORM_FEATURES` in `contracts.py`): knee range relative to the
  references (`knee_rom_ratio_to_baseline`), range as a percentage of the references'
  maximum, normalized knee speed, trunk-lean difference and knee-asymmetry difference;
- `stance_width_shift`: how far the stance width (ankle distance, in hip widths) moved
  from the references' median, wider or narrower;
- `arm_position_shift`: how far either wrist's typical position (relative to its
  shoulder, in the trunk's own frame, in torso lengths) moved from the references'.

Both shifts ignore normal rep-to-rep variation (0.3 hip widths and 0.35 torso lengths,
`SHIFT_TOLERANCE` in `data.py`); only the part beyond it counts. Rep duration is not an
input: speed is handled by the separate pace rule (below).

It is fitted on UI-PRMD's labelled reps, the train-pool KINECAL reps as assumed-correct
examples, and synthetic faults as incorrect examples at 30% of the incorrect class's
weight. The synthetic faults (`data/synthetic-train-pool.parquet`, made from train-pool
correct reps by `data_pipeline/synthetic.py`) are shallow, trunk lean, asymmetry, feet
wider, feet narrower and arms moved. Each is made by rigidly moving the rep's 3D body
points (bone lengths kept) and re-measuring every feature. Too-fast faults are left out:
they only change duration, which is not a classifier input.

### Rebuild it

`train.py` with no options builds exactly the kinecal-v4 recipe (`DEFAULT_RECIPE` in
`training.py`), but the stance and arm shifts come from the movement sidecar, so the gold
run must contain `movement_features.parquet` (`movement_v3`). A plain gold run from
`python -m data_pipeline.gold` (for example `data/gold/LATEST`) has only the three base
tables, and `train.py` refuses it. Build the sidecar first:

```powershell
form-analysis-model/.venv/Scripts/python.exe -X utf8 form-analysis-model/build_movement_data.py --output form-analysis-model/artifacts/movement-data-new
form-analysis-model/.venv/Scripts/python.exe -X utf8 form-analysis-model/train.py --gold-run form-analysis-model/artifacts/movement-data-new --output form-analysis-model/artifacts/kinecal-v4-new
```

`build_movement_data.py` defaults to `data/gold/LATEST` and the silver in
`data/sample-clean-data` (`--gold-run`, `--silver` to change them). It copies the gold
tables unchanged, needs matching silver rep keys for every gold rep, and records the
silver input hashes. An existing output directory is refused; use a fresh path for each run.

To regenerate the synthetic training file after the gold run changes:

```powershell
form-analysis-model/.venv/Scripts/python.exe -X utf8 -m data_pipeline.synthetic --roles train_pool --faults too_shallow trunk_lean asymmetry stance_wide stance_narrow arm_position --output form-analysis-model/data/synthetic-train-pool.parquet
```

### Training options

Each option changes one choice of the default recipe:

| Option | Default | Alternatives |
| --- | --- | --- |
| `--train-sources` | `ui_prmd kinecal` | any eligible sources, e.g. `ui_prmd` |
| `--fit-assumed-normal` | on: KINECAL train-pool reps fitted as correct (test-split people never) | `--no-fit-assumed-normal`: evaluation-only |
| `--model` | `logistic` | `boosted_trees`, or `auto` to pick the best UI-PRMD CV score |
| `--features` | `form_stance_arm`: the 5 form features plus stance and arm shifts | `form`: the 5 only (kinecal-v3); `movement`: the 5 plus all 33 movement measurements (38 inputs) |
| `--movement-reference` | `person_relative`: movement measurements as differences from the references | `raw`: absolute measurements (only with `--features movement`) |
| `--synthetic` | `data/synthetic-train-pool.parquet` | another `data_pipeline/synthetic.py` output, or `--no-synthetic` for real reps only |
| `--synthetic-weight` | `0.3` of the incorrect class's weight | any share between 0 and 1 |
| `--acceptance-gate` | off | experimental range/distance gate (see below) |
| `--seed`, `--selection-source`, `--manifest` | `490`, `ui_prmd`, the YouTube manifest (`DEFAULT_MANIFEST` in `paths.py`) | for experiments |

Before saving, training checks the result against the options and refuses it on a
mismatch, for example a listed source with no fitted reps (KINECAL without
`--fit-assumed-normal`) or features that differ from the requested set.

Each run saves `model.joblib` (estimator, input version and the fixed 0.5 threshold),
`report.json` / `report.md` (metrics, input hashes, dependency versions, calibration keys
and participant audit), `cv-<model>.csv` and `test.csv` (individual predictions; one CV
file per candidate trained), `cohort-checks.csv` (app-level flags on assumed-normal
reps) and `example-input.json` (a complete input for `predict.py`).

### Results

Held-out results (kinecal-v3 in brackets): it flagged 0/14 correct UI-PRMD test reps
(0/14), caught 15/20 incorrect ones (12/20), and flagged 8.6% of KINECAL (8.6%) and
17.5% of faller reps (12.5%). In leave-one-person-out CV it caught 66/80 incorrect
UI-PRMD reps (66/80) and flagged 2/56 correct ones (3/56). On synthetic faults made
from held-out people it caught 100% of wider-feet, 95% of narrower-feet and 23% of
moved-arm faults (all 9%), naming stance or arms as the top cause for 91-94% of the
caught stance faults and 34% of the arm faults; and 75% of shallow, 96% of trunk-lean
and 51% of asymmetry faults (83%, 93%, 62%). Those synthetic faults come from the same
generator as the training ones, so they flatter every model. Arm changes are hard to
learn because wrist tracking is noisy (especially Kinect with crossed arms) and normal
reps already move the wrists almost as much as a changed arm position. Stance width is
measured in 3D but is less reliable from a side view.

`kinecal-v4/report.json` records its gold run as a temporary cloud path
(`/tmp/claude-0/s/goldmv3`); the input hashes in the same file identify the data.

### Evaluation protocol

1. Load frozen `split_v1` participant assignments. Refuse duplicate keys,
   conflicting assignments and unsupported exercises or features. Synthetic reps come
   only from the separate `--synthetic` file, never from gold.
2. Keep usable reps with dataset-supplied labels, plus assumed-normal cohort reps
   (KINECAL). Exclude entire participants whose videos the curated manifest marks as
   AI-generated.
3. Reserve each participant's first three correct eligible reps in
   `(recording_id, rep_index)` order as references, topping up with their earliest other
   reps when fewer than three are correct. This stands in for the supervised setup
   session in which a clinician approves the person's reference reps. References are
   excluded from **both fitting and scoring**, including for held-out participants.
4. Leave one training-pool participant out. Each fitting fold uses the training
   sources (UI-PRMD labels and, by default, KINECAL train-pool reps as correct) plus the
   synthetic faults of that fold's fitting participants only; validation and test use
   real reps only. Median imputation, scaling and classifier parameters are learned
   inside each fitting fold. Training weights balance participant contribution and class mass.
5. Fit the chosen estimator (logistic by default; `--model auto` picks the best UI-PRMD
   participant-mean balanced accuracy, with logistic winning ties) on the training pool,
   then score the frozen test participants once. The threshold stays at 0.5; test
   scores never choose it or the model.

KINECAL supplies `assumed_normal` cohort assumptions, **not reviewed form labels**: its
false-alarm rates are a proxy for how often the app would interrupt ordinary movement.
The default `kinecal` cohort contains healthy adults and older non-fallers;
`kinecal_fallers` is reported separately and never fitted. Reports keep `label_source`
and a separate `cohort_checks` section.

Missing measurements remain null until fold-local median imputation. A hidden leg may
leave asymmetry unavailable. Models require the other four form features; legacy
six-input models require their other five. Reps missing them are excluded from
training and scoring and yield `insufficient_data` at prediction. Participants with
three or fewer eligible reps contribute only references. Incorrect is the positive
class; confusion matrices use `[[correct passed, correct flagged], [incorrect missed, incorrect flagged]]`.

## Shoulder abduction and side leg raise models

`ExerciseFormModel` (`form_analysis/exercise_model.py`, trained by `train_exercise.py`
and `form_analysis/exercise_training.py`) is a separate model per exercise with the same
recipe as sit-to-stand: five inputs, each the rep minus the median of the person's three
usable, correct reference reps, a scaled logistic classifier, synthetic faults at 20% of
the incorrect-class weight, and the cause taken from the largest adverse input. It does
not touch `FormModel`.

| Exercise | Model input | Measurement relative to the references | Synthetic fault |
|---|---|---|---|
| Shoulder abduction | `height_drop_deg` | Lower peak arm elevation (capped at 0, see below) | `too_low` |
| | `elbow_bend_deg` | Lower minimum elbow angle at the top | `elbow_bent` |
| | `arm_forward_deg` | Arm plane further forward of the side | `arm_forward` |
| | `shoulder_hike_shift` | Greater shoulder rise, in torso lengths | `shrug` |
| | `side_lean_shift_deg` | Greater sideways trunk tilt | `trunk_lean` |
| Side leg raise | `leg_height_drop_deg` | Lower peak frontal-plane thigh abduction | `too_low` |
| | `knee_bend_deg` | Lower minimum knee angle at the top | `knee_bent` |
| | `leg_forward_shift_deg` | Raised thigh further towards forward/back | `leg_forward` |
| | `hip_hike_shift` | Greater moving-hip rise, in torso lengths | `hip_hike` |
| | `leg_side_lean_shift_deg` | Greater sideways trunk tilt from the rep's start | `trunk_lean` |

The measurements come from `data_pipeline/shared/arm_features.py` and
`data_pipeline/shared/leg_features.py`, which select the moving limb per rep, derive
lateral/forward axes from the hips, exclude low-confidence joints and require 80% valid
frames. Unusable reps stay in gold but are left out of training, as are the three
references per person and unlabelled reps (a null label is unknown, not incorrect).

Synthetic reps (`data_pipeline/synthetic_arm.py`, `data_pipeline/synthetic_leg.py`) are
made only from correct, usable non-reference reps. Each perturbation moves joints,
preserves bone lengths, restores the hip-centred origin and recomputes all
measurements; it never edits a feature value directly. A candidate is rejected when its
named fault measurement fails to worsen by at least 10% of the sampled magnitude.
Magnitudes are fixed augmentation ranges, not clinical thresholds. Synthetic reps keep
the source participant and rep identifiers, so each validation fold excludes that
person's real and synthetic rows.

`train_exercise.py` refuses gold whose `feature_set_version` the recipe was not written
for, and a synthetic file that doesn't name the gold run it was made from. New runs need
exercise-scoped seeded gold splits with CV folds (`exercise_seeded_split_v2`): CV uses
train-pool participants only, and test participants and their synthetic rows are
excluded from every CV fit. The report holds `gold_run_id`, `input_sha256` and the
synthetic file's checksum, generator and source roles. Reported real results contain
only observed reps; synthetic detection and cause counts are listed separately, because
the real data supplies binary labels only.

### Shoulder abduction (shoulder-abduction-cloud-v3)

Trained in the cloud on UI-PRMD m07 plus REHAB24-6 Ex1, using only REHAB24's correct reps
(the recipe's `correct_only_sources`): REHAB24's "incorrect" label mixes raises that are
too low with overhead raises, so it can't teach these inputs. The height input is capped
at 0 (`floor_zero_inputs`), so raising higher than the references is not extra evidence
of a correct rep. A clear elbow bend from the heuristic (`heuristic_overrides`,
`elbow_bent` score above 0.5) fails a rep the model passed.

Results: leave-one-person-out CV caught 75/80 incorrect reps with 4/76 false alarms;
held-out people (REHAB24 3 and 5, UI-PRMD s02 and s03) 20/20 caught with 4/20 false
alarms, all from REHAB24. `shoulder-abduction-cloud-v1` (all REHAB24 labels: CV 79/110
caught, 14/76 false alarms) and `-v2` (correct-only REHAB24, no height cap: CV 73/80,
4/76) are the earlier cloud runs.

### Side leg raise (rehab24-side-leg-abduction-cloud-s2)

Trained in the cloud on REHAB24-6 only (gold `exercise-gold-rehab24-s2`), the only source
with side-leg labels. Leave-one-person-out CV (7 people) caught 46/58 incorrect reps and
flagged 17/67 correct ones; on the two held-out people it caught 21/25 and flagged 2/15.
Two inputs fitted the wrong sign (`leg_height_drop_deg` −0.80, `hip_hike_shift` −0.21),
so the model does not reward a higher lift as intended. Treat it as a prototype: the
heuristic also reviews leg height on reps the classifier passes
([heuristic README](../form-analysis-heuristic/README.md#side-leg-abduction)).

`artifacts/side-leg-abduction-v1` is the earlier local run (nine REHAB24 people, CV
67/83 caught and 22/82 false alarms; held-out 31/38 and 11/33). It and
`shoulder-abduction-v1` predate the split checks above: their CV included test people
and their reports name local paths only. The app doesn't use either. The local side-leg
run was built with:

```powershell
python -m infra.scripts.download_silver --run-id rehab24-v1-20261129-r2 --output data/training/side-leg-abduction-v1/silver
python -m data_pipeline.exercise_gold --silver data/training/side-leg-abduction-v1/silver --output data/training/side-leg-abduction-v1/gold --run-id side-leg-abduction-v1
Copy-Item data/training/side-leg-abduction-v1/silver/source.json data/training/side-leg-abduction-v1/gold/source.json
python -m data_pipeline.synthetic_leg --gold data/training/side-leg-abduction-v1/gold --silver data/training/side-leg-abduction-v1/silver --output data/training/side-leg-abduction-v1/synthetic-checked.parquet --roles train_pool test
python form-analysis-model/train_exercise.py --exercise side_leg_raise --gold data/training/side-leg-abduction-v1/gold --synthetic data/training/side-leg-abduction-v1/synthetic-checked.parquet --output form-analysis-model/artifacts/side-leg-abduction-v1
```

Load any exercise model through the same API:

```python
import joblib
model = joblib.load("form-analysis-model/artifacts/shoulder-abduction-cloud-v3/model.joblib")
prediction = model.predict(rep_measurements, reference_measurements)  # three usable good refs
```

### Arm mirror-invariance check

`check_arm_mirror.py` compares original and reflected **world skeletons**, then
recomputes arm features and a classifier's predictions. Reflection negates world X and
exchanges every anatomical left/right landmark ID; it preserves confidence, timestamps
and missing data. Each person's three reference skeletons are reflected too. This is a
diagnostic, not an inference normalization step or training augmentation.

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/check_arm_mirror.py `
    --silver data/training/side-leg-abduction-v1/silver/rehab24 `
    --gold data/gold/exercise-gold-rehab24-s2 `
    --model form-analysis-model/artifacts/rehab24-shoulder-abduction-cloud-s2/model.joblib `
    --output form-analysis-model/artifacts/rehab24-shoulder-abduction-cloud-s2/mirror-invariance.json
```

The saved audit ran on `rehab24-shoulder-abduction-cloud-s2` (a REHAB24-only shoulder
model), not the app's `shoulder-abduction-cloud-v3`; the features it checks are the same.
It covers 178 shoulder reps: 176 measurable mirrored pairs reverse the detected side, and
two remain unmeasurable. All five feature differences are zero, and all 67 scoreable
non-reference pairs (17 held-out) have identical probabilities, verdicts and causes. This
verifies symmetry after pose extraction; it does not establish MediaPipe's tracking
accuracy on real left-arm recordings.

## How a rep is assessed in the app

The backend calls `form_analysis/session_analysis.py`, which picks the model for the
exercise, selects the person's three approved reference reps (same camera view), and
attaches an assessment to each completed rep. Settings are read from
`form-analysis-model/.env`, with exported process variables taking precedence; see the
[heuristic README](../form-analysis-heuristic/README.md) for `FORM_FEEDBACK_MODE` and the
other switches. **When nothing is set, the code default is `llm` mode with fast live
inference off**; the API images and both `.env.example` files set `heuristic`.

- **With three approved references**, the classifier decides correct / incorrect. In
  heuristic mode the geometric checks pick the cue for an incorrect rep, and the
  personal range-and-distance gate (below) can refer an unusual rep for review.
- **Without three usable references** (for example a free account, whose plan is
  unlocked by a `self_guided` baseline with no recorded reps), heuristic mode skips the
  classifier (`classifier_status: skipped_missing_baseline`,
  `assessment_basis: heuristic_without_baseline`) and the geometric checks decide alone.
- `FORM_HEURISTIC_ONLY=true` skips the classifier for every exercise that has a heuristic.

Alongside the classifier, independent rules use the same three references:

- **Pace:** a rep shorter than 65% of the median reference duration gets an unhurried,
  steady-pace finding (`MIN_DURATION_RATIO` in `pace_checks.py`). There is no too-slow rule.
- **Range:** a knee shortfall of at least the greater of 15° or 25% of the median
  reference range produces a depth, extension or range finding (`movement_checks.py`),
  including on reps the classifier passed.
- **Stance and arms (sit-to-stand):** `stance_checks.py` and `arm_checks.py` compare
  stance width and arm position with the references. They are observations and never
  change the verdict.

Predictions keep these separate: `predicted_correct` and `probability_correct` come from
the classifier; `form_needs_review`, `pace_needs_review`, `movement_findings` and
`pace_findings` from the rules; `needs_review` combines them.

The browser also keeps partial sit-to-stand attempts (a shallow bend followed by
standing, or an incomplete rise followed by sitting): detection relaxes the opposite
endpoint of the hysteresis cycle, requires a 20° excursion and a 0.2 s dwell, and rejects
gaps in the signal, so the backend can coach a shallow attempt the live counter doesn't
count. Knee bending does not confirm chair contact or measure seat depth.

## Range-and-distance acceptance gate

In live **heuristic mode**, the classifier automatically uses a personal baseline gate
when three approved, usable reference reps exist for the same participant and camera
view. Both fast live assessment and uploaded sessions use it.
`FORM_BASELINE_GATE_ENABLED=false` disables it. Explicit heuristic-only mode skips the
classifier and gate; LLM mode keeps its existing behavior.

The personal gate checks **every input of the loaded classifier**: kinecal-v4 gets its
seven checks, a 38-input movement model all 38. Each comparison needs a finite
measurement and at least two finite observations in the three reference reps; missing
or unsupported measurements are listed in `unchecked_features` instead of creating an
error. It expands the references' range by three robust scales, with the noise floors
below, and uses a three-scale distance cutoff. These are broad prototype tolerances,
not thresholds calibrated from three observations. A gate referral reaches the
heuristic before the rep is counted; it does not alone establish a form error.
Per-rep `acceptance_gate.source: personal_baseline` and `enabled: true` identify
activation, and `status: partial`, `checked_features`, `unchecked_features` and
`distance_status` disclose what could be checked. With an approved baseline the
personal gate replaces any saved population gate for that assessment, using a
temporary model copy (`stored_gate_bypassed`); the saved classifier and its
probabilities are unchanged.

Prototype noise floors for every form, movement and shift input are in
`form_analysis/gate_tolerances.py`: 5° for angles, 0.1 for ROM ratio, 10 percentage
points for ROM percentage, 0.1 for timing fractions, 1 for counts, 0.15 for each shift,
and separate allowances for normalized speed, jerk and each normalized length. They have
**not** been estimated from approved webcam data.

### Offline population gate (experimental)

A population gate saved inside a model is **opt-in** (`train.py --acceptance-gate`).
`artifacts/movement-gated` is such a candidate: it flagged 95-97% of KINECAL reps and
86% of correct UI-PRMD test reps, so it is not used. New population gates default to
every classifier input; `--gate-features NAME ...` selects a subset, and
`--gate-noise-floors tolerances.json` overrides the floors, for example:

```json
{"knee_rom_ratio_to_baseline": 0.15, "trunk_lean_delta_deg": 7.0}
```

Limits use the good-reference 1st/99th percentiles plus the larger of the noise floor
and 0.5 IQR. Features with fewer than five observations are excluded, nearly constant
features leave the distance score, and missing measurements are never imputed into
support. Distance uses neighbours from distinct people with leave-participant-out
cutoffs, real correct fitting reps only (synthetic and assumed-normal reps excluded by
default), and at most 64 reps per participant.

To attach a calibrated gate to a copy of an existing classifier, keeping it frozen:

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/calibrate_gate.py `
  --model form-analysis-model/artifacts/kinecal-v4/model.joblib `
  --gold-run PATH_TO_APPROVED_WEBCAM_GOLD `
  --calibration-participants webcam:person-a webcam:person-b `
  --referral-budget 0.10 `
  --output form-analysis-model/artifacts/v4-gate-calibrated
```

The gold run needs approved normal webcam reps from several people, canonical labels and
participant splits (plus a matching movement sidecar for expanded models), with three
usable references and separate scored reps per participant. Calibration people are
excluded from gate fitting; the range and distance limits are widened to meet the
referral budget on normal calibration reps the classifier accepts, and test data never
tunes them. A 10% budget is not a guarantee of 10% on new users. The output holds
`model.joblib`, `report.json`, `calibration.csv` and `test.csv`; `gate_diagnostics_test`
reports range-only, distance-only, combined and unavailable referrals. Gate metrics
describe **referrals before heuristic review**, not confirmed errors. The command never
changes the app's model path.

Predictions keep `probability_correct` and `classifier_predicted_correct`. A gate-only
referral sets `heuristic_review_required`; in heuristic mode the heuristic result decides
the final verdict, and an unresolved referral stays unassessed rather than becoming an
incorrect attempt.

## Predict a rep

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/predict.py --model form-analysis-model/artifacts/kinecal-v4/model.joblib --input form-analysis-model/artifacts/kinecal-v4/example-input.json
```

The JSON contains `rep` (one object) and `calibration` (the three reference reps). Every
object needs `recording_id`, `rep_index`, `participant_id`, `exercise_id="sit_to_stand"`,
`is_usable=true` and the raw gold measurements:

| Field | Unit |
|---|---|
| `knee_rom_deg`, `hip_rom_deg` | degrees |
| `rep_duration_ms` | milliseconds |
| `trunk_lean_max_deg`, `knee_asymmetry_max_deg` | degrees |
| `knee_peak_velocity_norm` | dimensionless |

Models that use movement measurements (kinecal-v4 and expanded models) also need the
movement fields, with `movement_feature_version: "movement_v3"` (null values are
allowed); each artifact's `example-input.json` shows a complete input. Use JSON null for
unavailable measurements. All four reps must have distinct keys and the same participant,
and come from the same camera setup. Measurements come from the pipeline's segmented
MediaPipe **world** landmarks; pixels or unsegmented video cannot be passed directly.

For Python integration, put `form-analysis-model` on the module search path, load the
trusted artifact with `joblib.load`, and call `model.predict(rep, calibration)`. Joblib
uses pickle: only load trusted model files, with the saved dependency versions.

Prediction returns correctness, a probability score, plain-language assessment and, for
logistic regression, per-feature contributions to the correct-class log odds. Negative
contributions push toward incorrect. They are associations in the fitted model, not
demonstrated physical mistakes. Boosted trees return personal-reference replacement
effects: one input at a time is replaced by its reference value and the change in
correct-class log odds is measured. These are conditional sensitivities, not additive
or causal explanations. The API returns `corrections: []`: a binary classifier cannot
say which correction a rep needs (see the last section).

### Flagging joints

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/predict.py --model form-analysis-model/artifacts/kinecal-v4/model.joblib --input form-analysis-model/artifacts/kinecal-v4/example-input.json --joint-flag-threshold 1.0
```

In Python, call `model.predict(rep, calibration, joint_flag_threshold=1.0)`. The default
is `DEFAULT_JOINT_FLAG_THRESHOLD = 0.5` in `form_analysis/joint_flags.py`, separate from
the classifier's probability threshold. For each observed feature the adverse score is
`-(standardized_feature * correct_class_coefficient)`; a feature qualifies when this is
**strictly greater** than the threshold and the rep was classified incorrect. The unit is
a contribution to log odds. Correct and insufficient-data reps return empty flag lists;
imputed measurements never generate flags. Older six-feature boosted-tree artifacts
without attribution return `joint_flagging_status: "unsupported_model"`.

| Group | Supporting features | Joints (MediaPipe IDs) |
|---|---|---|
| `knee_range` | Knee ROM ratio and ROM percentage of reference maximum | Hip, knee and ankle of each measured leg |
| `knee_speed` | Normalized knee velocity | Hip, knee and ankle of each measured leg |
| `knee_asymmetry` | Knee-asymmetry difference | Both hip–knee–ankle chains together |
| `trunk_lean` | Trunk-lean difference | Shoulders and hips (11, 12, 23, 24) |
| `stance_width` | `stance_width_shift` | Hips and ankles (23, 24, 27, 28) |
| `arm_position` | `arm_position_shift` | Shoulders, elbows and wrists (11-16) |

Movement measurements (expanded models) map to their own joints from `SPECS` in
`movement_features.py`. Duration evidence (legacy models) appears under
`unlocalized_flags`. Optional input `signal_leg: "left" | "right" | "both"` keeps the leg
chosen by feature extraction; otherwise knee evidence maps to both chains. ROM ratio and
ROM percentage share a group scored by their **maximum** contribution, not their sum, and
each joint inherits the maximum score of its groups.

Output fields: `flagged_joint_ids`, `flagged_joints` (IDs, names, groups and scores),
`flagged_joint_groups` (with supporting evidence), `unlocalized_flags`,
`joint_flag_threshold` and `joint_flagging_status`.

### Direction, magnitude and descriptions

Each observed feature in `evidence`, each group's `supporting_features`, and each
`unlocalized_flags` entry includes a `comparison` object. For example, 45 degrees of knee
range against an 80-degree median reference produces:

```json
{
  "direction": "below_reference",
  "observed_value": 45.0,
  "reference_value": 80.0,
  "reference_kind": "calibration_median",
  "unit": "deg",
  "signed_difference": -35.0,
  "absolute_difference": 35.0,
  "percent_difference": -43.75,
  "description": "Knee range of motion was 43.8% smaller than the median of your reference reps."
}
```

Directions are `above_reference`, `below_reference`, `at_reference` or `unavailable`. The
signed difference is observed minus reference; the percentage is
`100 * signed_difference / abs(reference_value)` (undefined for a zero reference, in
which case the description uses physical units). ROM ratio uses the median reference
ROM, while ROM percentage uses the maximum, so the two can point in different
directions. Descriptions say "greater/smaller" relative to the references; they do not
label a measurement "too high/low" or prescribe a correction.

## Optional LLM feedback (`FORM_FEEDBACK_MODE=llm`)

The app's default heuristic mode makes no LLM calls; this layer is used only in `llm`
mode, by `predict.py --llm` and by `feedback.py`. It produces **one or two short coaching
sentences** from the most useful one or two findings, with prompt version `coaching_v7`
(`form_analysis/feedback_prompt.py`) shared by every caller and exercise. Output contains
no numbers, reference language or feature names. Reduced knee range alone supports a
fuller-movement cue, not a phase-specific diagnosis, and longer duration is never a
reason to hurry. It uses the
[OpenAI Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create)
with [structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
through the official Python SDK.

The default model is **`gpt-5.6-luna`**, a cost-focused model (as checked November 22,
2026: $0.20 per million input tokens and $1.20 per million output tokens; see the
[model page](https://developers.openai.com/api/docs/models/gpt-5.6-luna) for current
pricing). In development testing, cues took up to about 10 s in this mode (not benchmarked),
against about 0.2 s measured end to end for heuristic cues, which is why heuristic
mode is the default.

1. Install the optional dependencies:

   ```powershell
   form-analysis-model/.venv/Scripts/python.exe -m pip install -r form-analysis-model/requirements-llm.txt
   ```

2. Create `form-analysis-model/.env` (Git-ignored; the file must be named `.env`) and add
   your key. `.env.example` holds only the feedback-mode settings, so add these lines
   yourself:

   ```dotenv
   OPENAI_API_KEY=sk-...
   # Optional; these are the defaults.
   OPENAI_MODEL=gpt-5.6-luna
   OPENAI_REASONING_EFFORT=none
   OPENAI_MAX_OUTPUT_TOKENS=768
   OPENAI_TIMEOUT_SECONDS=30
   ```

   Keep the key on the Python/backend side. Process environment variables override this
   file; the loader does not modify your process environment or interpolate values. No
   key is included in logs, output or configuration repr.

3. Generate a prediction with feedback:

   ```powershell
   form-analysis-model/.venv/Scripts/python.exe form-analysis-model/predict.py --model form-analysis-model/artifacts/kinecal-v4/model.joblib --input form-analysis-model/artifacts/kinecal-v4/example-input.json --joint-flag-threshold 1.0 --llm
   ```

   The result adds `llm_feedback` with `summary`, the selected `finding_ids`, the
   `exercise` context, source `findings`, the API model name and token usage. On
   failure the classifier result is still printed with an error status, and the command
   exits with status 1.

To explain a previously saved **prediction output** (not the raw rep input):

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/feedback.py --input path/to/prediction.json
```

`--dry-run` previews the selected findings without credentials or an API call;
`--env-file` selects a different dotenv file.

```python
from form_analysis.llm_feedback import generate_feedback

prediction = model.predict(rep, calibration, joint_flag_threshold=1.0)
prediction["llm_feedback"] = generate_feedback(prediction)
```

The request timeout defaults to 30 seconds with one SDK retry. Refusals, truncated or
malformed output, unknown or duplicate finding references, more than two selected
findings, numerical or jargon-heavy or overlong summaries, and generic pace/support text
for a known depth, extension, range, trunk, symmetry, foot or arm finding are rejected
(with one retry). The request contains the exercise context, selected feature names,
joint chains and numeric comparisons; it excludes participant IDs, recordings, raw
landmarks, images and video, and sets `store=False` (which does not imply zero retention
under every API account policy). Correct reps, insufficient data and incorrect reps
without usable findings get local wording without an API request.

When model findings and movement checks are both present, the request uses
`feedback_basis: "combined_findings"` and a finding found by both keeps both `sources`
(`model_attribution`, `reference_relative_check`, `observation`,
`provided_measurement`). The API also accepts exercise-independent structured
`findings` with an `exercise` object (`id`, `name`, optional
`description`/`instructions`), so other exercises can reuse it without prompt changes:

```python
prediction = {
    "status": "assessed", "predicted_correct": False,
    "exercise": {"id": "calf_raise", "name": "Calf raises",
                 "instructions": "Hold a chair for support, lift your heels, then lower slowly."},
    "findings": [{
        "feature": "heel_height_m", "measurement": "Heel lift height",
        "comparison": {"direction": "below_reference", "observed_value": 0.03,
                       "reference_value": 0.06, "signed_difference": -0.03,
                       "absolute_difference": 0.03, "percent_difference": -50.0,
                       "unit": "m", "reference_kind": "calibration_median"},
    }],
}
feedback = generate_feedback(prediction)
```

Finding-ID validation provides traceability, not proof that every sentence is grounded.
Review generated wording against real examples before using it with end users.

## Package organization

The scripts in this folder are the command entry points (`train.py`, `train_exercise.py`,
`predict.py`, `feedback.py`, `build_movement_data.py`, `calibrate_gate.py`,
`check_arm_mirror.py`, `check_flags.py`, `replay.py`). Reusable code lives in
`form_analysis`; it returns results, while commands handle arguments and console output.

| Responsibility | Modules |
|---|---|
| Input contracts and validated gold data | `contracts.py`, `data.py` |
| Sit-to-stand estimators and inference (`FormModel`) | `estimators.py`, `model.py` |
| Per-exercise models (shoulder, side leg) | `exercise_model.py`, `exercise_training.py`, `exercise_registry.py` |
| Explanations and rule checks | `attribution.py`, `comparisons.py`, `joint_flags.py`, `movement_checks.py`, `pace_checks.py`, `stance_checks.py`, `arm_checks.py` |
| Acceptance gates | `acceptance_gate.py`, `personal_gate.py`, `gate_calibration.py`, `gate_tolerances.py` |
| Training data and synthetic faults | `synthetic.py`, `movement_data.py`, `cohort_checks.py` |
| Training, evaluation and reports | `training.py`, `evaluation.py`, `reporting.py` |
| App assessment and reference policy | `session_analysis.py`, `references.py`, `session_data.py`, `demo_integration.py` |
| Settings | `runtime_config.py` (reads `form-analysis-model/.env`) |
| LLM feedback | `feedback_config.py`, `feedback_prompt.py`, `findings.py`, `feedback_validation.py`, `llm_feedback.py`, `feedback_runtime.py`, `errors.py` |
| Offline replay | `replay.py` |
| Trusted model loading and local file defaults | `artifacts.py`, `storage.py`, `paths.py` |

`FormModel` stays at `form_analysis.model.FormModel` so existing joblib files load.
`form_analysis/__init__.py` puts the repository root on the module search path so the
commands can import `data_pipeline`.

## Other saved artifacts

None of these is loaded by the app.

| Artifact | What it is |
|---|---|
| `initial` | First model (November 21): logistic on six features including duration, UI-PRMD only. CV balanced accuracy 0.950; test 0.799 (13/18 incorrect caught, 2/16 false alarms). Its references were the first three reps by filename, which could include an incorrect rep. |
| `kinecal-v1` | Boosted trees on the six original features, fitted with KINECAL as correct (selected by CV; UI-PRMD test balanced accuracy 0.750). |
| `kinecal-v2` | Five form features, KINECAL fitted as correct, no synthetic faults (the real-only fallback, `--features form --no-synthetic`). |
| `kinecal-v3` | Five form features with signal-edited shallow, trunk-lean and asymmetry faults. |
| `movement-gated` | 38-input movement model with the population acceptance gate; the gate flags nearly every normal rep. |
| `shoulder-abduction-v1`, `side-leg-abduction-v1` | Local exercise models (see above). |
| `shoulder-abduction-cloud-v1`, `-v2` | Earlier cloud shoulder runs (see above). |
| `rehab24-shoulder-abduction-cloud-s2` | Shoulder model on REHAB24 only, used for the mirror audit. |
| `replays/4c0bdafd-...` | Old replay summaries for one demo session; rebuild from the original landmark payloads instead. |

## History and offline tools

These sections describe earlier candidates. Their artifacts (`movement-v2-final`,
`movement-kinecal-real-only`, `movement-synthetic-feedback-check`, `replay-expanded-v2`,
`replay-gpt-check`, `replay-coaching-check`) were local and are not in the repository.

- **Expanded movement candidate (November 22).** Boosted trees on the six original
  features plus 27 `movement_v2` measurements (33 inputs). UI-PRMD CV balanced accuracy
  0.957 and test 0.851, but it flagged all four correct webcam test reps, so it was never
  the default. The measurement set has since grown to 33 (`movement_v3`, adding three
  wrist-position measurements per arm), defined in
  [`movement_features.py`](../data_pipeline/shared/movement_features.py): standing
  posture, lateral lean, rise timing, smoothness, standing sway, foot setup, and per-leg,
  per-foot and per-arm measurements. UI-PRMD has no heel or toe landmarks, so the heel-rise
  and foot-angle features have no training coverage (`feature_coverage_training` in
  `report.json`). These are observations, not diagnoses: heel movement is a foot-geometry
  proxy, wrist proximity cannot establish pushing force, and phase timing is estimated
  from kinematics. Train one with `--features movement` on a gold run with the sidecar.
- **Real-only and pace-separated candidates (November 25).** Removing duration from the
  classifier and adding the separate pace rule lowered UI-PRMD test balanced accuracy from
  0.799 to 0.740 without fixing KINECAL false alarms; the person-relative references,
  KINECAL fitting and synthetic faults that followed led to kinecal-v2 to v4.
- **Replay.** `replay.py` reprocesses saved landmark payloads (session JSON files or a
  participant's landing directory) into isolated silver and gold outputs, a
  `replay-report.json`, and per-rep `inputs/<session-id>/rep-<index>.json` files that work
  with `predict.py`. It makes no LLM requests and doesn't touch live references. It
  scores with the app's sit-to-stand model (`DEFAULT_REPLAY_MODEL_PATH`, the same as
  `DEFAULT_MODEL_PATH`) unless you pass `--model`:

  ```powershell
  form-analysis-model/.venv/Scripts/python.exe form-analysis-model/replay.py data/frontend/landing/demo-user
  ```

- **Capture demo.** `python -m data_pipeline.demo.server --form-model PATH` runs the older
  local capture demo ([demo README](../data_pipeline/demo/README.md)); the product app is
  `backend/` and `frontend/`.

## Model choice

Regularized logistic regression on per-rep features was compared with a small
gradient-boosted tree classifier (scikit-learn's histogram implementation, to avoid a
LightGBM dependency). With ten UI-PRMD participants and few reviewed webcam reps,
logistic regression on person-relative features was kept: trained on the same data,
boosted trees caught fewer incorrect held-out reps and flagged more older-adult reps,
and the promotion gate rejected a boosted-trees candidate (kinecal-v1 is the one time
CV selected boosted trees). A temporal CNN, GRU or transformer is a later
experiment once many more independent people and labelled sequences exist. Participant
IDs, labels, filenames, dataset names and camera views never enter a classifier, and
preprocessing is fitted inside each training fold with grouped validation (see
scikit-learn's [leakage guidance](https://scikit-learn.org/stable/common_pitfalls.html)
and [grouped cross-validation](https://scikit-learn.org/stable/modules/cross_validation.html)).

## Moving toward specific natural-language corrections

The labels say only whether a rep is correct, so a binary classifier cannot learn
whether an incorrect rep needs a depth, symmetry, trunk or foot-placement correction.
The synthetic faults give known causes for testing cause attribution, but they are
generated, not observed. The next model should be **multi-label**: one rep can have
several mistakes.

1. Define a reviewer-approved mistake vocabulary and observable criteria. Annotate each
   rep with explicit positive, negative or unknown labels for every type; an unannotated
   mistake must not silently become a negative example. Link annotations by the existing
   rep key, and agree any schema extension with the team.
2. Collect varied real webcam reps from independent target users, camera views and
   reference sessions.
3. Train one detector per mistake on known labels, with the same participant
   boundaries. Evaluate per-type precision, recall and false alarms on real held-out
   users; tune thresholds using training validation only.
4. Map supported detections to reviewed language templates, as the heuristic cues do
   now. An optional LLM can later paraphrase the structured findings, constrained to the
   detected mistake; it should not invent a correction from a binary score.
