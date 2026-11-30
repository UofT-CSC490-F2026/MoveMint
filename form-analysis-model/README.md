# Sit-to-stand form analysis

## Arm mirror-invariance diagnostic

`check_arm_mirror.py` compares original and reflected **world skeletons**, then
recomputes arm features and the trusted local classifier's predictions. Reflection
negates world X and exchanges every anatomical left/right landmark ID; it preserves
confidence, timestamps and missing data. Each person's three reference skeletons
are reflected too. This is a diagnostic, not an inference normalization step or
training augmentation. No models or split assignments are changed.

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/check_arm_mirror.py `
    --silver data/training/side-leg-abduction-v1/silver/rehab24 `
    --gold data/gold/exercise-gold-rehab24-s2 `
    --model form-analysis-model/artifacts/rehab24-shoulder-abduction-cloud-s2/model.joblib `
    --output form-analysis-model/artifacts/rehab24-shoulder-abduction-cloud-s2/mirror-invariance.json
```

The REHAB24 audit covers 178 shoulder repetitions: 176 measurable mirrored pairs
reverse the detected side, and two remain unmeasurable. All five feature differences
are zero. All 67 scoreable non-reference pairs (17 held-out) have identical model
probabilities, verdicts and causes. The JSON records the model, gold and silver
checksums and is a local diagnostic, separate from the published cloud artifacts.

Regression tests cover both starting sides, each fault and combined faults,
body-aligned reflection after yaw/translation/scale changes, double reflection,
joint-ID/confidence preservation, and missing tracking. Calibrated synthetic
heuristic tests cover all camera-view options, unclipped scores, personal baseline
subtraction and selected cues. Real source clips do not provide the validated
standing calibration required by those heuristics, so their real-data audit is
limited to features and classifier predictions.

This verifies symmetry after pose extraction. It does not establish MediaPipe's
tracking accuracy or classifier performance on real left-arm recordings.

## Separate side-leg-abduction model

`artifacts/side-leg-abduction-v1/` is a separate `ExerciseFormModel` for the
canonical exercise `side_leg_raise`. It follows the shoulder-abduction workflow
from commits `3620096` and `783f109`: compare each repetition with the median of
the person's first three usable, correct reference repetitions, fit a scaled
logistic classifier, and report leave-one-person-out and held-out-person results.
The shoulder model's recipe and saved artifact remain unchanged.

The leg model uses five measurements from `exercise_measurements_v4` gold:

| Model input | Measurement relative to personal references | Synthetic fault |
|---|---|---|
| `leg_height_drop_deg` | Lower peak frontal-plane thigh abduction | `too_low` |
| `knee_bend_deg` | Lower minimum knee angle at the top | `knee_bent` |
| `leg_forward_shift_deg` | Greater deviation of the raised thigh towards forward/back | `leg_forward` |
| `hip_hike_shift` | Greater moving-hip rise, in torso lengths | `hip_hike` |
| `leg_side_lean_shift_deg` | Greater sideways trunk tilt from the rep's start | `trunk_lean` |

`data_pipeline.shared.leg_features` selects the moving leg per repetition and
derives lateral/forward axes from the hips. It excludes low-confidence joints and
requires 80% valid frames. Source repetitions and labels remain in gold even when
quality checks fail. The classifier omits unusable repetitions and the three
reference repetitions per person.

The input is the version-pinned, accepted REHAB24 silver run
`rehab24-v1-20261129-r2`, which already excludes transposed videos. No video
inference is repeated. Gold and synthetic data are rebuilt locally from those
verified world landmarks. The artifact report records the accepted source
reference and object versions/checksums.

From the repository root, with the project environment and an active AWS session:

```powershell
python -m infra.scripts.download_silver --run-id rehab24-v1-20261129-r2 --output data/training/side-leg-abduction-v1/silver
python -m data_pipeline.exercise_gold --silver data/training/side-leg-abduction-v1/silver --output data/training/side-leg-abduction-v1/gold --run-id side-leg-abduction-v1
Copy-Item data/training/side-leg-abduction-v1/silver/source.json data/training/side-leg-abduction-v1/gold/source.json
python -m data_pipeline.synthetic_leg --gold data/training/side-leg-abduction-v1/gold --silver data/training/side-leg-abduction-v1/silver --output data/training/side-leg-abduction-v1/synthetic-checked.parquet --roles train_pool test
python form-analysis-model/train_exercise.py --exercise side_leg_raise --gold data/training/side-leg-abduction-v1/gold --synthetic data/training/side-leg-abduction-v1/synthetic-checked.parquet --output form-analysis-model/artifacts/side-leg-abduction-v1
```

Use fresh output paths for a new run. Synthetic repetitions are made only from
correct, usable non-reference repetitions. Each perturbation moves joints,
preserves leg/pelvis bone lengths, restores the hip-centred origin, and recomputes
all measurements; it never edits a feature value directly. A candidate is also
rejected when its named fault measurement fails to worsen by at least 10% of the
sampled magnitude, preventing a rotation from accidentally improving an existing pose.
Magnitudes are fixed
augmentation ranges, not clinical thresholds or values selected using test labels.
Synthetic repetitions receive 20% of the incorrect-class weight, matching the arm
recipe. They retain the source participant and repetition identifiers.

`--roles train_pool test` generates synthetic diagnostics for every person, as in
the arm model report. Each validation fold excludes that person's real and
synthetic rows. New training runs require exercise-scoped seeded gold splits with
CV folds (`exercise_seeded_split_v2`). CV uses train-pool participants only; test
participants and all synthetic rows derived from them are excluded from every CV
fit and validation fold. `cv.csv` includes the frozen fold ID. The saved classifier
also excludes all gold test people. Unlabelled reps are left out, never counted as
incorrect.

`train_exercise.py` refuses gold whose `feature_set_version` the recipe was not written
for, and a synthetic file that doesn't name the gold run it was made from
(`synthetic_arm`/`synthetic_leg` record it). The report holds `gold_run_id`,
`input_sha256` and the synthetic file's checksum, generator and source roles.
The app loads `shoulder-abduction-cloud-v3` for shoulder abduction (cloud run train-shoulder-abduction-006 on
UI-PRMD m07 + REHAB24 Ex1, using only REHAB24's correct reps; see the recipe's `correct_only_sources`).
Its height input is capped at 0 (`floor_zero_inputs`), so raising higher than the references is not extra
evidence of a correct rep, and a clear elbow bend from the heuristic (`heuristic_overrides`, score > 0.5) fails
a rep the model passed.
`side-leg-abduction-v1` and `shoulder-abduction-v1` predate these checks: their CV
included test people and their reports name local paths only. The training code lives in
`form_analysis/exercise_training.py`; shoulder abduction also trains in the cloud with a
gate and `promote`, as does side leg raise (`infra/WORKFLOW.md`, "Shoulder abduction and side leg raise: cloud training"). Reported real
results contain only observed repetitions, and synthetic detection/cause counts
are listed separately. Cause labels are available for synthetic faults; the real
dataset supplies binary correctness labels only.

Load the separate artifact through the same API as the arm model:

```python
import joblib
model = joblib.load("form-analysis-model/artifacts/side-leg-abduction-v1/model.joblib")
prediction = model.predict(rep_measurements, reference_measurements)  # three usable good refs
```

This adds an offline model; it does not change the backend's active exercise or
classifier selection. See the artifact's `report.md` for measured results and
`report.json` for its recipe, participant split and source provenance.

The first artifact uses 192 usable real repetitions from nine people, reserving
three references per person. Leave-one-person-out validation catches 67/83 real
incorrect repetitions and flags 22/82 correct repetitions. The saved model, fitted
on five train-pool people, catches 31/38 incorrect repetitions and flags 11/33
correct repetitions from four held-out people. The false-alarm rate and synthetic
cause results are limitations of this baseline; it has not been activated in the
app. The arm model's reported results come from UI-PRMD, so those numbers are not
a direct comparison with this REHAB24 model.

Train a binary **correct / incorrect** classifier using the existing `a2` gold
features. This directory contains the new model code, tests, commands and local
artifacts. It reuses the canonical geometry and baseline functions in
`data_pipeline/shared/features.py`; it does not change the schemas, datasets,
existing `a2-final:a2/models` registry or AWS deployment. The local capture demo integrates
these classifiers and optional GPT feedback; see [demo setup](../data_pipeline/demo/README.md).

## Range-and-distance acceptance gate

In live **heuristic mode**, the classifier automatically
uses a personal baseline gate when three approved, usable reference reps exist
for the same participant and camera view. Both fast live assessment and uploaded
sessions use it. No classifier retraining or artifact replacement is required;
restart the backend to load this code. Without an approved baseline, the existing
heuristic-without-baseline path remains in use. Explicit heuristic-only mode
continues to skip the classifier and gate. LLM mode retains its existing behavior.

This personal gate checks **every input of the loaded classifier**, not a fixed
four-feature subset. A 38-feature movement model gets all 38 checks; v4's smaller
feature list remains smaller. Each comparison needs a finite measurement and at
least two finite observations in the three approved baseline reps. Missing or
unsupported measurements are listed in `unchecked_features` instead of creating
an automatic error. Individual range checks remain active on comparable features
even when too little joint coverage is available for a distance score.

The personal gate compares those measurements with the three reference
reps, expanding ranges by three robust scales with the noise floors described
below. Its distance cutoff is also three scales. These are broad prototype
tolerances, not thresholds statistically calibrated from three observations.
Gate referrals reach the existing heuristic before counting; they do not alone
establish a form error. Per-rep `acceptance_gate.source: personal_baseline` and
`enabled: true` identify activation. `FORM_BASELINE_GATE_ENABLED=false` disables
automatic personal gating if needed. With an approved baseline, the personal gate
replaces any saved population gate for that assessment, using a temporary model
copy. `stored_gate_bypassed` records this; the saved classifier, probability score
and artifact remain unchanged. Without an approved baseline, an attached
population gate retains its existing behavior.

The offline population gate is **experimental and opt-in** in both the Python training API and CLI.
The demo default remains `kinecal-v4`; ordinary retraining does not enable a gate.
The previous full-feature gate rejected most normal webcam reps. Its functional
tests did not establish useful performance on webcam or older-adult movement.

New population gates also default to every classifier input. An explicit
`--gate-features NAME ...` can select a subset for an experiment; no subset is
silently selected. This default change does not rebuild arrays in old artifacts.

Prototype noise floors cover every canonical form, movement and shift input in
`form_analysis/gate_tolerances.py`: 5 degrees for angles, 0.1 for ROM ratio,
10 percentage points for ROM percentage, 0.1 for timing fractions, 1 for counts,
and separate allowances for normalized speed, jerk and each normalized length.
They set minimum range margins and scale floors, replacing microscopic numerical
tolerances. These values have **not** been estimated from approved webcam data.
Supply `--gate-noise-floors tolerances.json` to override them, for example:

```json
{"knee_rom_ratio_to_baseline": 0.15, "trunk_lean_delta_deg": 7.0}
```

Limits use the good-reference 1st/99th percentiles plus the larger of the noise
floor and 0.5 IQR. Nearly constant features are excluded from multivariate
distance; a known noise floor still permits a broad range check. Features with
fewer than five observations are excluded. Unsupported measurements are reported
without automatically rejecting a rep. Missing measurements are never imputed
into support. For offline population gates, inadequate coverage produces
`status: unavailable`, not evidence of a specific form mistake. For personal
gates, `status: partial`, `checked_features`, `unchecked_features`, baseline
observation counts, feature ranges and `distance_status` disclose what could
actually be checked.

Distance uses shared observed coordinates and neighbours from distinct people.
Initial cutoffs use training-only leave-participant-out distances. The gate uses
real correct fitting reps only, excluding synthetic and assumed-normal examples
by default. Each participant supplies at most 64 reference reps.

To experiment during classifier training, explicitly add `--acceptance-gate`:

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/train.py --gold-run PATH_TO_MOVEMENT_GOLD --features movement --acceptance-gate --output form-analysis-model/artifacts/experimental-gated
```

For a controlled v4 comparison, **keep the existing classifier frozen** and use
the new calibration command instead. Prepare a gold run containing approved
normal webcam reps from several people, canonical labels and participant splits.
Expanded classifiers need a matching-version movement sidecar. Each participant
needs three usable reference reps plus separate scored reps. Reserve entire
`train_pool` participants for budget calibration, different participants for gate
fitting, and independent `test` participants for evaluation. Do not label webcam
reps correct using this classifier's own predictions. Use new participants or
sessions for evaluating transfer; an old classifier may already have seen its
original training participants.

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/calibrate_gate.py `
  --model form-analysis-model/artifacts/kinecal-v4/model.joblib `
  --gold-run PATH_TO_APPROVED_WEBCAM_GOLD `
  --calibration-participants webcam:person-a webcam:person-b `
  --referral-budget 0.10 `
  --output form-analysis-model/artifacts/v4-gate-calibrated
```

The command excludes calibration people from gate fitting, then expands the joint
range/distance limits to meet the empirical additional-referral budget on approved
normal calibration reps that the classifier accepts. It refuses insufficient
coverage instead of silently widening around missing data. Classifier weights,
imputation and probabilities are preserved. Test data never tunes the limits.
A 10% calibration budget is not a guarantee of 10% on new users.

The immutable output contains `model.joblib`, `report.json`, `calibration.csv`,
and `test.csv` when test rows exist. Inspect `gate_diagnostics_test` (and
`gate_diagnostics_cv` for training): range-only, distance-only, combined and
unavailable counts, reasons, normal out-of-range feature counts, and additional
normal referrals. Classifier-only metrics are retained for direct comparison.
Gate metrics describe **referrals before heuristic review**, not confirmed errors.
Compare webcam referrals and real/synthetic extreme-error detection before
selecting a candidate. Existing gate artifacts must be rebuilt to get new scales
and feature selection. This command never changes the demo model path.

Predictions preserve `probability_correct` and `classifier_predicted_correct`.
A gate-only referral sets `heuristic_review_required` and a pending review status.
In heuristic mode, heuristic results resolve the final verdict: normal movement
can count, while a confirmed mistake remains uncounted. Pending or unavailable
review remains unassessed in the frontend and does not become a cached incorrect
attempt. LLM mode does not silently accept an unresolved heuristic referral.

## Package organization

The scripts at this directory's root remain the command entry points. Reusable
workflows live in `form_analysis`; they return results, while commands handle
argument parsing and console output.

| Responsibility | Modules |
|---|---|
| Input contracts and validated gold data | `contracts.py`, `data.py` |
| Estimator fitting and versioned inference | `estimators.py`, `model.py` |
| Model explanations and measured review checks | `attribution.py`, `comparisons.py`, `joint_flags.py`, `movement_checks.py`, `pace_checks.py` |
| Cohort-assumed-normal evaluation | `cohort_checks.py` |
| Training, evaluation and report persistence | `training.py`, `evaluation.py`, `reporting.py` |
| Live reference policy and demo orchestration | `references.py`, `session_data.py`, `demo_integration.py` |
| Coaching configuration, prompt and validation | `feedback_config.py`, `feedback_prompt.py`, `findings.py`, `feedback_validation.py` |
| Coaching requests, bounded workers, client pooling and errors | `llm_feedback.py`, `feedback_runtime.py`, `errors.py` |
| Offline replay and movement sidecar building | `replay.py`, `movement_data.py` |
| Trusted model loading and local file defaults | `artifacts.py`, `storage.py`, `paths.py` |

`FormModel` stays at `form_analysis.model.FormModel` for existing joblib files.
The established estimator helpers, feedback imports and demo reference helpers
are re-exported from their original modules. CLI arguments and prediction JSON
fields are preserved; model scores, reference ordering and movement-check
tolerances are unchanged by the refactor.

The demo accepts any object implementing the small `AssessmentModel` protocol
and an optional feedback callable. Network requests remain deferred and cached.
Pure finding/response validation has no SDK dependency; OpenAI and dotenv are
loaded only when remote coaching/configuration is requested. Invalid finding
containers raise `FeedbackError` at that boundary. Repository path adaptation
for the sibling `a2` package is isolated in `form_analysis/__init__.py`.

The capture demo streams completed, validated rep feedback using three shared
workers and reusable SDK clients. Concurrent requests for the same session join
one job; cues are never reused across different reps. Recording measurements
are cached independently of reference selection, with source/pipeline-version
invalidation and full-precision baseline reconstruction. See
[latency behavior and telemetry](../data_pipeline/demo/README.md#feedback-latency-and-measurement-caching).

Use the existing unittest command below to check behavior. The suite covers
participant separation, logistic/tree explanations, partial-attempt coaching,
real demo/replay processing, artifact validation and optional dependencies.

## KINECAL and separate pace coaching

The current training policy is **real form labels only**, with duration excluded
from the form classifier. New basic models use five inputs (`FORM_FEATURES`) and
`model_input_version: "form_without_duration_v1"`; expanded models use those five
plus the 27 movement measurements. The canonical gold schema still stores all
six original measurements, so old artifacts and existing data remain readable.
Existing saved models retain their feature lists and scoring behavior.

New artifacts enable an independent pace check: a rep shorter than 65% of the
median of three reference durations supplies an unhurried, steady-pace coaching
finding. This is a prototype coaching tolerance, not a clinical speed limit.
There is no too-slow rule; longer duration alone cannot change a new classifier's
probability or trigger the pace check. Duration-normalized movement shape and
optional within-rep timing measurements remain available to the form model.

Predictions separate `form_needs_review`, `pace_needs_review`, `movement_findings`
and `pace_findings`. `needs_review` includes either kind of review.
`probability_correct` remains the classifier score; for new gated artifacts,
`predicted_correct` additionally requires the acceptance gate to pass. Pace
findings have no joint IDs and reach the existing deferred/cached coaching path,
including when the classifier passes the rep.

KINECAL supplies `assumed_normal` cohort assumptions, **not reviewed form labels**.
Its first three usable eligible reps are calibration only. Later reps are scored
for cohort flag rates, with no balanced accuracy or incorrect-detection claim.
They are never fitted as supervised form labels, even if `kinecal` is included
in `--train-sources`. Reports retain `label_source` and distinguish cohort
assumptions from actual form labels. The default `kinecal` cohort contains
healthy adults and older non-fallers; `kinecal_fallers` is reported separately.
These sources are not equivalent to a dataset exclusively of seniors with
verified good form.

Training reports include classifier metrics and a separate `cohort_checks`
section for app-level form review, pace cues, overall review and available
coaching findings. `cohort-checks.csv` preserves individual assessed reps.
No LLM requests are made during training or these checks.

From the repository root, train the historical real-only candidate (UI-PRMD labels only,
CV-selected estimator) without synthetic data:

```powershell
form-analysis-model/.venv/Scripts/python.exe -X utf8 form-analysis-model/train.py --train-sources ui_prmd --no-fit-assumed-normal --model auto --output form-analysis-model/artifacts/movement-kinecal-real-only-new
```

The local `artifacts/movement-kinecal-real-only/trained` run reproduced the initial
model's KINECAL classifier counts of 20/57 train-pool and 21/58 test flags.
Removing duration gave 21/57 and 17/58; including the separate pace rule gave
22/57 and 20/58 overall reviews. UI-PRMD test balanced accuracy fell from 0.799
to 0.740. This implements pace/form separation, but **does not establish a
solution to senior false alarms**. The parent directory's `comparison.json` records both saved
models on the same merged gold data. No thresholds were tuned on these results.
The demo default remains the original model; to inspect the candidate, restart:

```powershell
form-analysis-model/.venv/Scripts/python.exe -m data_pipeline.demo.server --form-model form-analysis-model/artifacts/movement-kinecal-real-only/trained/model.joblib
```

## Experimental synthetic training and combined coaching

Synthetic fitting is an explicit research option; it is not enabled by the
current real-only training method. Generation and diagnostic scoring remain
available for testing detection and coaching on senior movement sources.

Synthetic training and reference-relative movement checks use the same inference
and coaching path. `train.py --synthetic PATH` adds faults only to fitting folds
for their own training participants. Calibration, validation, model selection and
test scoring use real reps. `--synthetic-weight` optionally controls synthetic
reps' share of the incorrect class's fitting weight. These options work with both
the current form features and expanded movement inputs; missing expanded
synthetic observations are imputed during fitting, not fabricated as landmarks.

The synthetic labels teach the binary classifier. At inference, the model uses
measured features and personal references; it does not require `synthetic_fault`
or send training labels to GPT. Reference-relative depth/extension checks still
request coaching when the learned classifier passes a rep.

Newly trained boosted trees save `tree_attribution_enabled: true`, including
trees selected during synthetic training. Their
`attribution_method: "person_reference_replacement"` replaces one input at a time
with its personal-reference value and measures the correct-class log-odds change.
Original relative features use the canonical baseline formulas; optional movement
measurements use observed calibration medians. Features missing a reference do
not produce these effects. This avoids using a faulty training-population mean
as the comparison. Effects remain conditional sensitivity, not additive or causal
explanations. Existing logistic artifacts and older tree explanation contracts
remain compatible; retrain an older six-feature tree to enable the new policy.

Coaching findings carry a sanitized `sources` list:

| Source | Meaning |
|---|---|
| `model_attribution` | A thresholded feature effect from the classifier |
| `reference_relative_check` | A measured depth, extension, range or shorter-duration pace check |
| `observation` | An observed comparison requested for replay review |
| `provided_measurement` | A caller-supplied structured measurement |

If model findings and movement checks are both present, GPT receives both with
`feedback_basis: "combined_findings"`. It chooses useful distinct cues without
counting a correlated depth/range issue twice. When both paths identify the same
feature, a single finding retains both sources. Pure model feedback keeps
`thresholded_findings`; check-only feedback uses `movement_checks`. The existing
deferred feedback endpoint and caching behavior apply to every case.

`score_flags` now preserves knee endpoints and optional movement observations.
Its `detected` metric still measures the classifier alone; `needs_review`,
`movement_check_detected`, `coaching_available`, `coaching_sources` and
`coaching_features` show how the combined feedback path behaves.

An isolated local compatibility candidate is at
`artifacts/movement-synthetic-feedback-check/trained/model.joblib`. Its
`feedback-check.json` audit covers 128 synthetic faults from frozen test
participants: 100 produced model-only findings and 28 produced both model and
reference-check findings. Deferred coaching was tested with mocked responses;
the audit made no live GPT requests. These synthetic checks establish execution
and feedback availability, not webcam or clinical accuracy. The candidate remains
historical and experimental; it predates duration separation. Inspect its real-data metrics in `trained/report.json` before
choosing a model for a session. On the 34 UI-PRMD test reps, its balanced accuracy
is 0.764 versus the initial model's 0.799, with four false alarms versus two among
16 correct reps. The demo's existing default is unchanged.

To try that candidate, restart the backend from the repository root:

```powershell
form-analysis-model/.venv/Scripts/python.exe -m data_pipeline.demo.server --form-model form-analysis-model/artifacts/movement-synthetic-feedback-check/trained/model.joblib
```

## Coaching and partial attempts (November 25, 2026)

The frontend pipeline now retains returned partial attempts: a shallow bend
followed by standing, or an incomplete rise followed by sitting. Detection
relaxes the opposite endpoint of the existing hysteresis cycle, requires a
20-degree excursion and the existing 0.2-second dwell, and rejects missing
samples/time gaps in the segmented signal. A final half cycle that never
returns to its starting posture is still omitted. The browser's rough live
counter still counts full stand-ups; the backend also assesses partial attempts.
Default `segment_reps` behavior and training datasets are unchanged.

Predictions include **`movement_findings` and `needs_review`**, separately from
the learned `predicted_correct` and `probability_correct`. Transparent prototype
checks compare existing gold knee minimum/maximum angles and range with three
reference reps. A shortfall must reach the greater of 15 degrees or 25% of the
median reference range. A higher minimum knee angle identifies a shallower
bend; a lower maximum identifies less extension. With no endpoint finding,
reduced range produces a phase-neutral finding. These checks do not need
retraining, do not change the classifier probability, and are independent of
the model attribution threshold. The demo shows "Flagged for review" when
either the classifier or the checks request review. Shallow attempts whose
minimum knee angle never falls below the existing seated threshold cannot
supply movement references.

Coaching sends measured checks and thresholded model findings to GPT, including
shortfalls the classifier passed. The prompt prioritizes specific movement
cues in plain language. Response validation rejects generic pace/support text
for known depth, extension, range, trunk, symmetry, foot or arm findings, and
retries once before reporting a feedback error. This keyword check catches
generic substitutions; it is not a complete semantic verifier. Caller-supplied
measurements and exercises still work. No landmarks are sent to GPT.

These tolerances are engineering defaults for review, not validated clinical
limits. Reliable reference reps from the same camera setup remain essential;
unreviewed references can themselves contain poor form. Knee bending does not
confirm chair contact or measure physical seat depth. Restart the backend to
load these changes; replay saved camera logs to regenerate older assessments.

## Expanded movement candidate (November 22, 2026)

The original model below uses six features. The new experimental `movement_v2`
candidate described here accepted **33 inputs: those six plus 27 movement measurements**.
New training excludes duration and uses 32 expanded inputs. The historical candidate is
saved locally at `artifacts/movement-v2-final/model.joblib`. The demo keeps the
original model as its default because the expanded model's webcam transfer is poor.
This remains a binary classifier; it has no new mistake-type training labels.

The additional measurements are defined in
[`movement_features.py`](../data_pipeline/shared/movement_features.py):

| Category | Additional measurements |
|---|---|
| Standing posture | Knee angle, hip angle, trunk lean in a near-maximum knee-extension window |
| Lateral lean | Maximum trunk lean along the body's horizontal left/right axis |
| Timing | Rise-time fraction; difference between trunk and knee peak-speed times during the estimated rise |
| Smoothness | Rise knee-speed peak count, low-speed fraction, normalized pelvis jerk |
| Standing-window stability | Shoulder-midpoint movement relative to the ankle midpoint, normalized by torso length |
| Foot setup/movement | Initial stance width, initial forward/backward foot offset, maximum change in relative foot spacing |
| Each leg separately | Knee range, normalized peak knee speed, peak-speed time within the rep |
| Each foot separately | Initial heel-to-toe direction relative to body forward; heel-to-toe height increase from rep start |
| Each arm separately | Wrist excursion relative to shoulder; minimum wrist-to-thigh-segment distance; median wrist position forward of, above and outward from the shoulder in the trunk's frame (added in `movement_v3`) |

These are observations, not diagnoses. Heel movement is a foot-geometry proxy,
not confirmed loss of floor contact. Wrist proximity cannot establish pushing
force. Relative foot spacing cannot identify which foot moved or detect both
feet translating together. The standing window can occur at the beginning of a
standing-start rep; sway is not a validated post-rise balance test. Existing rep
segmentation still omits unfinished movements. Phase timing is estimated from
kinematics, without measured seat-off or chair contact.

New signals require at least 90% usable samples, visible endpoints, and no
missing run longer than three frames. Missing joints remain null. Extrema and
estimated intervals carry session timestamps in `movement_events`; these locate
measurements, not the exact onset of a validated form error. Laterality belongs
to an explicitly measured side; bilateral features still have unresolved sides.

### Training and evaluation

Expanded measurements are stored in a versioned `movement_features.parquet`
sidecar. Existing gold/silver schemas, frozen labels, participant splits and the
old artifact are preserved. Training uses the same three separate calibration
reps and participant-held-out validation. New numeric features enter as raw
measurements in their documented units; fold-local imputation and scaling are
learned from fitting participants. Their displayed comparisons use calibration
medians. They are not all person-relative classifier inputs.

| Evaluation | Expanded candidate |
|---|---:|
| Selected model | Boosted trees |
| UI-PRMD participant-mean CV balanced accuracy | 0.957 |
| UI-PRMD test balanced accuracy | 0.851 |
| UI-PRMD incorrect detection | 16/18 |
| UI-PRMD false alarms | 3/16 |
| Webcam CV incorrect detection | 1/3 |
| Webcam CV false alarms | 0/1 |
| Webcam test false alarms | 4/4 |

The run fits 136 UI-PRMD reps and scores 34 UI-PRMD plus four webcam test reps.
The original model's UI-PRMD test balanced accuracy was 0.799. These repeatedly
examined test participants are not a new independent benchmark, and four webcam
reps do not establish deployment accuracy. The expanded candidate falsely flags
all four correct webcam test reps.

UI-PRMD supplies no heel/toe landmarks, so **both heel-rise and both foot-angle
features have zero fitting coverage**. They are accepted and measured for webcam
replay, but the current model cannot learn detections from them. Check
`feature_coverage_training` in `report.json`, and `untrained_features` in prediction
outputs. Entirely absent columns are imputed to constant zero inside fitting;
they do not provide learned discrimination or flags.

Expanded boosted trees support flags using **single-feature replacement
sensitivity**: replace one standardized feature by zero (its imputed training
mean), hold the others fixed, and compare correct-class log odds. These effects
are not additive explanations, SHAP values, causal effects, or confidence. Their
threshold controls displayed sensitivity evidence, not the classification.
Logistic models retain their additive coefficient contributions. Legacy tree
artifacts retain their previous unsupported-flagging behavior. New flagged
groups carry `measurement_events` where an event is available. Optional GPT
feedback accepts the new structured comparisons without receiving joint streams.

To reproduce the expanded run, use fresh output directories:

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/build_movement_data.py --output form-analysis-model/artifacts/movement-data-new
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/train.py --gold-run form-analysis-model/artifacts/movement-data-new --features movement --train-sources ui_prmd --no-fit-assumed-normal --model auto --output form-analysis-model/artifacts/movement-new
```

`--features movement` is required: a movement sidecar in the gold run no longer switches
the feature set by itself, and `--features movement` without one is refused.

The builder requires matching silver rep keys for every frozen gold rep. It copies
the original gold tables unchanged and records silver input hashes. The model
report hashes the sidecar too. Expanded prediction requires all new field names
(null is allowed), `movement_feature_version: "movement_v3"`, and at least one
observed additional measurement, as well as the original five required signals.
Old six-feature JSON cannot reconstruct the additional measurements.

### Try the saved replay data

For **frontend camera-log replay with GPT feedback**, start the backend and
`data_pipeline/demo/frontend`, open http://localhost:5173, and use the **Camera log** panel.
Leave **Generate AI feedback** enabled and try saved `demo-user` session
**4c0bdafd** at the default **0.5** threshold. Browser replay automatically uses
the expanded model and calls the existing deferred feedback endpoint. When no
thresholded findings exist, it sends up to six observed reference comparisons
for a clearly labeled **GPT observation review (replay test)**. These observations
do not explain the classifier decision or establish form errors. Rep 2 was tested
successfully with a live request; `artifacts/replay-gpt-check/result.json` holds
that response. This mode preserves predictions/flags and includes correct-like
reps with usable comparisons. Missing-data/reference reps remain local. See the
[browser replay instructions](../data_pipeline/demo/README.md#replay-the-camera-log-in-the-browser-with-gpt-feedback).

From the repository root:

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/replay.py data/frontend/landing/demo-user
```

This defaults to `artifacts/movement-v2-final/model.joblib`. Supply `--model` to
select another trusted candidate, `--output` for a fresh destination, or
`--joint-flag-threshold 1.0` to change the flags. Inputs can be original session
JSON files or a participant's landing directory. Include enough eligible reps
to reserve three references per participant and camera view; a single three-rep
session supplies only references. Existing `artifacts/replays/.../rep-*.json`
files contain old summaries, so use the original landmark payloads to rebuild.

Replay writes isolated silver/gold outputs, a `replay-report.json`, session
results with measurements/events/assessments, and reusable
`inputs/<session-id>/rep-<index>.json` files for every assessed rep. Those inputs
work with `predict.py --input ... --model ...`, including adjustable thresholds
and optional `--llm`. Replay itself makes no GPT requests. It does not modify
live references or apply live reference-reset exclusions: references come only
from supplied sessions. Select compatible camera setups when combining history.

The checked local replay at `artifacts/replay-expanded-v2` processes 14 sessions:
15 assessed reps, six reference reps across camera views, and nine reps with
insufficient data. This verifies execution, not correctness of those predictions;
the replay sessions have no reviewed correctness labels.

To use the expanded model in the capture demo:

```powershell
form-analysis-model/.venv/Scripts/python.exe -m data_pipeline.demo.server --form-model form-analysis-model/artifacts/movement-v2-final/model.joblib
```

Restart the backend to switch models. The existing movement-feedback cards show
supported flags; expanded measurements and event timestamps are included in the
raw response. All 39 model/package tests and 45 frontend/gold tests pass, including
synthetic heel movement, occlusion, translation invariance, side-specific flags,
tree sensitivity, and replay-to-prediction parity. No live webcam or GPT call was
used for this validation.

## Model choice

Start with **regularized logistic regression on per-rep movement features**, and
compare it with a small **gradient-boosted tree classifier**. There are only ten
UI-PRMD participants and relatively few reviewed webcam reps. The existing A2
experiments already favour logistic regression on person-relative features.
A temporal CNN, GRU or transformer is a later experiment when substantially more
independent people and labelled sequences are available. An LLM is not needed
to learn the binary label.

The original two candidates use the same six features: knee range relative to the
person's reference, duration relative to the reference, normalized knee velocity,
range as a percentage of reference maximum, trunk-lean delta and knee-asymmetry
delta. Participant IDs, labels, filenames, dataset names and camera views never
enter the classifier. Tree boosting uses scikit-learn's histogram implementation
to keep this package independent of LightGBM and its OpenMP setup.

Preprocessing belongs inside each training fold; grouped validation keeps one
person's reps together. See scikit-learn's
[leakage guidance](https://scikit-learn.org/stable/common_pitfalls.html) and
[grouped cross-validation documentation](https://scikit-learn.org/stable/modules/cross_validation.html).

## Run

Python 3.11 or 3.12, from the repository root. PowerShell:

```powershell
python -m venv form-analysis-model/.venv
form-analysis-model/.venv/Scripts/python.exe -m pip install -r form-analysis-model/requirements.txt
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/train.py
form-analysis-model/.venv/Scripts/python.exe -m unittest discover -s form-analysis-model/tests -v
```

On macOS/Linux replace `.venv/Scripts/python.exe` with `.venv/bin/python`.
These minimal requirements support the existing gold files without installing
video extraction or AWS packages. PyArrow 19.0.1 is the version tested here;
the repository's complete A2 environment has its own requirements. Avoid mixing
the two environments when reproducing a saved artifact.

Training defaults to `data/gold/LATEST`. If no gold exists, first run the existing
`python -m data_pipeline.gold` in the A2 environment. To pin an input and destination:

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/train.py --gold-run data/gold/gold-20261023T222109Z-9581fa43 --output form-analysis-model/artifacts/my-run
```

An existing output directory is refused. Each run saves:

- `model.joblib`: selected estimator, input version and fixed threshold.
- `report.json` / `report.md`: candidate comparison, final test metrics, input
  hashes, dependency versions, calibration keys and participant audit.
- `cv-logistic.csv`, `cv-boosted_trees.csv`, `test.csv`: individual predictions.
- `cohort-checks.csv`: app-level cohort flags, when assumed-normal reps exist.
- `example-input.json`: a complete input for the prediction command.

The demo's default model is `artifacts/kinecal-v4/model.joblib`: a logistic model on
the five form features plus two comparisons with the person's three reference reps,
fitted on UI-PRMD, train-pool KINECAL reps as correct examples, and synthetic faults as
incorrect examples at 30% of the incorrect class's weight.

- `stance_width_shift`: how far the stance width (ankle distance, in hip widths) moved
  from the references' median, wider or narrower.
- `arm_position_shift`: how far either wrist's typical position (relative to its
  shoulder, in the trunk's own frame, in torso lengths) moved from the references'.

Both ignore normal rep-to-rep variation (0.3 hip widths and 0.35 torso lengths,
`SHIFT_TOLERANCE` in `data.py`); only the part beyond it counts. They come from the
movement sidecar, so training needs `movement_features.parquet` (`movement_v3`) in the
gold run; the app measures them live for every rep.

The synthetic faults (`data/synthetic-train-pool.parquet`, made from train-pool correct
reps by `data_pipeline/synthetic.py`) are shallow, trunk lean, asymmetry, feet wider, feet
narrower and arms moved. Each is made by rigidly moving the rep's 3D body points (bone
lengths kept) and re-measuring every feature. Too-fast faults are left out: they only
change duration, which is not a classifier input, and the pace rule covers speed.
`artifacts/kinecal-v3` is the five-feature version (signal-edited shallow, trunk-lean
and asymmetry faults) and `artifacts/kinecal-v2` the five-feature version without
synthetic faults. `train.py` with no options builds exactly the kinecal-v4 recipe
(`DEFAULT_RECIPE` in `training.py`). Rebuild it from the repository root with:

```powershell
form-analysis-model/.venv/Scripts/python.exe -X utf8 form-analysis-model/build_movement_data.py --output form-analysis-model/artifacts/movement-data-new
form-analysis-model/.venv/Scripts/python.exe -X utf8 form-analysis-model/train.py --gold-run form-analysis-model/artifacts/movement-data-new --output form-analysis-model/artifacts/kinecal-v4-new
```

Each option changes one choice of that recipe:

| Option | Default | Alternatives |
| --- | --- | --- |
| `--train-sources` | `ui_prmd kinecal` | any eligible sources, e.g. `ui_prmd` |
| `--fit-assumed-normal` | on: KINECAL train-pool reps fitted as correct (test-split people never) | `--no-fit-assumed-normal`: evaluation-only |
| `--model` | `logistic` | `boosted_trees`, or `auto` to pick the best CV score |
| `--features` | `form_stance_arm`: the 5 form features plus stance and arm shifts | `form`: the 5 only (kinecal-v3); `movement`: plus every movement measurement |
| `--synthetic` | `data/synthetic-train-pool.parquet` | another `augment.py` output, or `--no-synthetic` for real reps only |
| `--synthetic-weight` | `0.3` of the incorrect class's weight | any share between 0 and 1 |

Before saving, training checks the result against the options and refuses it on a
mismatch, for example a listed source with no fitted reps (KINECAL without
`--fit-assumed-normal`) or features that differ from the requested set.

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

To regenerate the synthetic training file after the gold run changes:

```powershell
form-analysis-model/.venv/Scripts/python.exe -X utf8 -m data_pipeline.synthetic --roles train_pool --faults too_shallow trunk_lean asymmetry stance_wide stance_narrow arm_position --output form-analysis-model/data/synthetic-train-pool.parquet
```

The original model remains at `artifacts/initial/model.joblib`.
Generated artifacts and the virtual environment are Git-ignored. Use a fresh
output path for a new experiment; no registration or production promotion occurs.

## Evaluation protocol

1. Load frozen `split_v1` participant assignments. Refuse duplicate keys,
   conflicting assignments, unsupported exercise/features and synthetic rows.
2. Keep usable reps with dataset-supplied or explicitly reviewed labels, plus
   assumed-normal cohort checks. Exclude
   entire participants whose videos the curated manifest marks as AI-generated.
3. Reserve each participant's first three correct eligible reps in
   `(recording_id, rep_index)` order as calibration, topping up with their
   earliest other reps when fewer than three are correct. This stands in for a
   supervised setup session in which the person's reference reps are checked.
   Recompute the relative features using the canonical A2 formulas. Those reps are excluded from **both fitting and scoring**, including for
   held-out participants. This is a personalized assessment protocol: a new user
   must also provide a separate calibration set.
4. Leave one training-pool participant out. Fit only UI-PRMD by default; other
   training-pool sources are scored as external CV checks. Cohort assumptions
   never enter supervised fitting; they may seed explicitly requested research
   augmentation using training-pool participants only. Median imputation,
   scaling and classifier parameters are learned inside each fitting fold.
   Training weights balance participant contribution and class mass.
5. Select the highest participant-mean balanced accuracy on UI-PRMD CV, with
   logistic regression winning exact ties. Refit only that candidate on the
   UI-PRMD training pool, then score frozen test participants once. The threshold
   stays at 0.5; test scores never choose it or the model.

Missing measurements remain null until fold-local median imputation. A hidden
leg may leave asymmetry unavailable. New models require the other four form
features; legacy six-input models require their other five. Such missing reps
are excluded from training/scoring and yield `insufficient_data` at prediction.
Participants with three or fewer eligible reps contribute only calibration.
An entirely missing training column is retained as a constant zero by the
imputer; this is an estimator input convention, not a measured joint value.

For experiments, `--train-sources ui_prmd youtube`, `--selection-source`, `--seed`
and `--manifest` are available. Explicitly select the source whose participant
mean balanced accuracy should determine the winner. Each fitting fold and the
selection source need both labels. Per-source metrics are never pooled for model
selection. Incorrect is the positive class; confusion matrices use
`[[correct passed, correct flagged], [incorrect missed, incorrect flagged]]`.

### Initial result, November 21, 2026

Pinned gold: `gold-20261023T222109Z-9581fa43`. Of 225 input reps, 218 are eligible
after quality/AI exclusions, 40 become calibration, 140 receive CV predictions,
and 38 receive test predictions. The selected classifier fits 136 UI-PRMD reps.

| Model | UI-PRMD participant-mean CV balanced accuracy | Standard deviation |
|---|---:|---:|
| Logistic regression | 0.950 | 0.044 |
| Boosted trees | 0.925 | 0.058 |

Selected logistic regression: UI-PRMD test balanced accuracy **0.799**, incorrect
detection **0.722**, false alarms **0.125** (34 reps, two participants). Webcam CV
detects **0 of 3 incorrect reps**, with **0 of 1 correct reps** falsely flagged;
webcam test has **0 of 4 correct reps** falsely flagged and no incorrect reps.
This is a working training baseline, with inadequate evidence for senior-webcam
deployment. These results use separate label-free calibration and are not directly
comparable with A2 reports that use label-selected `correct_loo` references.

Calibration order is a filename-based offline proxy, not guaranteed chronology.
Its reps can be incorrect; a future product needs a verified reference collection
procedure. The existing project has examined this test set in earlier experiments,
so this run is not a new independent benchmark. Webcam counts are tiny, and a
single rep materially changes the metrics. Probability scores are not calibrated
confidence estimates.

## Predict a rep

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/predict.py --model form-analysis-model/artifacts/initial/model.joblib --input form-analysis-model/artifacts/initial/example-input.json
```

The JSON contains `rep` (one object) and `calibration` (three objects). Every object
needs `recording_id`, `rep_index`, `participant_id`, `exercise_id="sit_to_stand"`,
`is_usable=true`, and these raw gold measurements:

| Field | Unit |
|---|---|
| `knee_rom_deg`, `hip_rom_deg` | degrees |
| `rep_duration_ms` | milliseconds |
| `trunk_lean_max_deg`, `knee_asymmetry_max_deg` | degrees |
| `knee_peak_velocity_norm` | dimensionless |

Use JSON null for unavailable measurements. All four reps must have distinct keys
and the same participant. Calibration needs nonzero knee range and positive
duration. Labels are not needed at inference. Keep calibration and assessed reps
in the same camera setup. Compute raw measurements using the existing A2 feature
pipeline from segmented MediaPipe **world** landmarks; pixels or unsegmented
video cannot be passed directly to this classifier. The capture demo uses its
existing pipeline to compute these measurements and attaches assessments on the
Python backend through `form_analysis/demo_integration.py`.

For Python integration, put `form-analysis-model` on the module search path,
load the trusted local artifact with `joblib.load`, and call
`model.predict(rep, calibration)`. Joblib uses pickle; only load trusted model
files, using the saved dependency versions.

Prediction returns correctness, a probability score, plain-language assessment
and, for logistic regression, per-feature contributions to the correct-class log
odds. Negative contributions push toward incorrect, positive toward correct.
Contributions include scaling and can be affected by correlated features. They
are associations in the fitted model, not demonstrated physical mistakes or
causal evidence. Newly trained boosted trees return personal-reference replacement
effects; older expanded artifacts retain their training-mean replacement effects.

### Flagging joints and compound movement groups

Joint flagging works with existing saved logistic models, without retraining:

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/predict.py --model form-analysis-model/artifacts/initial/model.joblib --input form-analysis-model/artifacts/initial/example-input.json --joint-flag-threshold 1.0
```

In Python, call `model.predict(rep, calibration, joint_flag_threshold=1.0)`.
The default constant is `DEFAULT_JOINT_FLAG_THRESHOLD = 0.5` in
`form_analysis/joint_flags.py`. This setting is separate from the classifier's
probability decision threshold. It accepts finite nonnegative values.

For each observed feature, the adverse score is
`-(standardized_feature * correct_class_coefficient)`. A feature qualifies when
this score is **strictly greater** than `joint_flag_threshold`, and the rep has
been classified as incorrect. The unit is a contribution to log odds, not a
probability or confidence. Increasing the threshold reduces the flags without
changing the classification. Correct and insufficient-data reps return empty
flag lists. An incorrect rep can also have no qualifying localized evidence.
Imputed measurements do not generate evidence or flags. Older six-feature
boosted-tree artifacts without attribution enabled return
`joint_flagging_status: "unsupported_model"` with empty flags. Newly trained trees
use adverse personal-reference replacement effects with the same flag threshold.

| Group | Supporting features | Compound measurement chain |
|---|---|---|
| `knee_range` | Knee ROM ratio and ROM percentage of reference maximum | Hip, knee and ankle of each measured leg |
| `knee_speed` | Normalized knee velocity | Hip, knee and ankle of each measured leg |
| `knee_asymmetry` | Knee-asymmetry delta | Both hip–knee–ankle chains together |
| `trunk_lean` | Trunk-lean delta | Both shoulders and hips together |

Duration evidence appears under `unlocalized_flags`; it does not identify a
particular joint. Optional input `signal_leg: "left" | "right" | "both"` preserves
the leg selected by A2 feature extraction. If absent, knee evidence maps to both
chains with unresolved laterality. One-leg input cannot produce an asymmetry
group. Bilaterally averaged features cannot identify which side is responsible.

Output fields:

- `flagged_joint_ids`: all qualifying MediaPipe landmark IDs, sorted and unique.
- `flagged_joints`: IDs, names, associated groups and scores.
- `flagged_joint_groups`: compound chains with their supporting feature evidence.
- `unlocalized_flags`: qualifying evidence that cannot identify joints.
- `joint_flag_threshold` and `joint_flagging_status`: the setting and availability.

ROM ratio and ROM percentage are correlated descriptions of the same movement.
They share a group whose score is their **maximum** qualifying adverse
contribution; they are not summed. Each joint similarly inherits the maximum
score of its qualifying groups. This avoids double-counting overlapping evidence.
Several groups may still flag the same joint; all group associations are kept.

On the initial example, threshold `1.0` returns joint IDs
`[23, 24, 25, 26, 27, 28]` under the compound `knee_asymmetry` group, plus a separate
duration flag. These joints are the geometry supporting the model decision.
The flag is not proof that each joint caused an error. Current compound groups
encode known measurement relationships; the additive logistic classifier does
not learn new interactions between joints or localize the error in time.

### Direction, magnitude and descriptions

Each observed feature in `evidence`, each group's `supporting_features`, and
each `unlocalized_flags` entry includes a `comparison` object. For example,
45 degrees of knee range against an 80-degree median reference produces:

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

Directions are `above_reference`, `below_reference`, `at_reference`, or
`unavailable`. The signed difference is observed minus reference; percentage is
`100 * signed_difference / abs(reference_value)`. A zero reference has no defined
percentage, so the description uses the absolute difference in physical units.
Missing measurements/references produce null differences and an explicit
unavailable description. Equality uses a small numerical tolerance.

Comparisons use the same canonical calibration baselines as inference. ROM ratio
uses median reference ROM, while ROM percentage uses the maximum reference ROM;
the two can legitimately point in different directions. Duration uses
milliseconds, trunk lean and knee asymmetry use degrees. Normalized knee speed
is compared with the median normalized speed of available calibration reps for
description only; the classifier's speed input remains its existing per-rep
dimensionless feature. This is not a statement about absolute physical speed.

Each compound group's `descriptions` lists the comparisons of its qualifying
features. For asymmetry, the description names the difference between the left
and right knee angles while retaining both chains as the flagged group.
Per-joint entries keep their group links, so a joint can be linked to several
descriptions without duplicating the joint itself.

Direction comes from measured differences, independently of whether a model
contribution is positive or negative. These descriptions say "greater/smaller"
or "longer/shorter" relative to calibration; they do not label a measurement
"too high/low" or prescribe a correction. Correct reps also carry comparisons
in their evidence, but continue to have empty flag lists. Existing saved models
work without retraining, using the same API and CLI.

## Optional GPT feedback

The feedback layer produces **one or two short coaching sentences**, prioritizing
the most useful one or two findings. Prompt version `coaching_v4` is shared by
all callers, with no replay-specific or exercise-specific instructions. Exercise
ID, name and optional description/instructions are supplied as input. The feedback
layer has no fixed exercise registry or implicit sit-to-stand default. Output contains
no numerical values, calibration/reference language, technical feature names,
or per-feature explanation list. For example: "Try sitting back onto the chair
and standing tall through a fuller, comfortable movement. Keep both legs working
evenly as you rise." Reduced knee range alone does not identify whether sitting
depth or standing extension is incomplete, so it supports a fuller-movement cue,
not a definitive phase-specific diagnosis. Normalized peak speed alone does not
establish that a person moved too fast, and longer duration is not a reason to hurry.

The demo displays the coaching summary and keeps numeric explanations inside
collapsed **Movement details** and raw output. Restart the backend, refresh the
frontend and replay again to replace an older cached response. Live tests of
the supplied reduced-range/asymmetry example and `4c0bdafd` Rep 2 produced concise
coaching; results are in `artifacts/replay-coaching-check/`. It uses the
[OpenAI Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create)
and [structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
through the official Python SDK.

The default is **`gpt-5.6-luna`**, documented as a cost-focused model in the former
nano tier. As checked November 22, 2026, text pricing is $0.20 per million input
tokens and $1.20 per million output tokens. Model access depends on your API
account. See the [official model page](https://developers.openai.com/api/docs/models/gpt-5.6-luna)
for current pricing and availability. The model is configurable in `.env`.

1. Optional dependencies have been installed in the local virtual environment.
   For a fresh environment, run:

   ```powershell
   form-analysis-model/.venv/Scripts/python.exe -m pip install -r form-analysis-model/requirements-llm.txt
   ```

2. Open `form-analysis-model/.env` and fill in `OPENAI_API_KEY`. It is already
   created and Git-ignored. `.env.example` is the tracked template for new clones.
   Keep the key on the Python/backend side. Process environment variables override
   this file; the loader does not modify your process environment or interpolate
   values. No key is included in logs, output or configuration repr.

3. Generate a prediction with feedback:

   ```powershell
   form-analysis-model/.venv/Scripts/python.exe form-analysis-model/predict.py --model form-analysis-model/artifacts/initial/model.joblib --input form-analysis-model/artifacts/initial/example-input.json --joint-flag-threshold 1.0 --llm
   ```

   Existing classification fields are preserved and `llm_feedback` is added.
   The result includes `summary`, one or two selected `finding_ids` for traceability,
   canonical `exercise` context, source `findings`, the API model name and token
   usage. `feedback` remains an empty array for compatibility; it no longer holds
   numerical explanations for every finding.
   On feedback failure, the classifier result is still printed with an error
   status under `llm_feedback`, and the command exits with status 1.

To explain a previously saved **prediction output** (not the raw rep input):

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/feedback.py --input path/to/prediction.json
```

Add `--dry-run` to preview selected findings without loading credentials or making
an API call. `--env-file` can select a different dotenv file for this standalone
command. All JSON results are printed to stdout for capture or integration.

Python integration:

```python
from form_analysis.llm_feedback import generate_feedback

prediction = model.predict(rep, calibration, joint_flag_threshold=1.0)
prediction["llm_feedback"] = generate_feedback(prediction)
```

`OPENAI_REASONING_EFFORT=none` keeps this paraphrasing task lightweight, and
`OPENAI_MAX_OUTPUT_TOKENS=768` caps the response size. The request timeout defaults
to 30 seconds with one SDK retry; changing to another model may require adjusting
its supported reasoning effort. The JSON format and finding references are
validated before accepting a completed response. Refusals, truncated output,
malformed responses, unknown/duplicate finding references, more than two selected
findings, numerical/jargon-heavy or overlong summaries and API errors are rejected.

The request contains caller-supplied exercise context, selected feature names, joint
chains and numeric comparisons. Numbers are evidence for the model, not text
to repeat to the user. It excludes participant IDs, recordings, raw landmarks, images,
video, arbitrary input descriptions and unrelated fields. Duration findings
remain unlocalized. Requests set `store=False`; this does not imply zero retention
under every API account policy. In ordinary capture/CLI use, correct reps,
insufficient data, and incorrect reps without usable thresholded comparisons
receive local wording without an API request. Browser replay explicitly sets
`feedback_mode: "observed_measurements"`: assessed reps without thresholded findings
can use observed comparisons instead, with `feedback_basis: "measurement_comparisons"`
and the same coaching prompt used for every request. Input `feedback_basis`
distinguishes observations from thresholded findings without referring to a replay.
It does not fabricate flags or mistake labels. Running prediction without `--llm`
never invokes the LLM.

The feedback API also accepts exercise-independent structured `findings`, so it
can be reused by future exercise detectors without editing the prompt. Supply
an `exercise` object with `id`, `name`, and optional `description`/`instructions`;
an ID alone can alternatively be supplied as `exercise_id` (a readable name is
derived). For example:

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

New measurement identifiers require readable `measurement` labels; existing model
flags retain their canonical labels. Tests cover calf raises, one-leg standing,
and shoulder raises with identical prompts, including the observation path. This
generalizes the feedback interface, not the current sit-to-stand-only classifier
or pose-feature extraction.

The prompt maps supported observations to gentle exercise practice cues, without
claiming a validated mistake type or inferring a specific weak side or missing
movement phase. Finding-ID validation provides traceability for a selected subset;
it does not prove every sentence is factually grounded. Review generated wording
against real examples before using it with end users. Tests cover actual SDK
serialization/parsing with a mocked transport, and the new wording was also
checked with two live requests. These wording checks do not validate clinical
effectiveness or the classifier's camera accuracy.

## Moving toward specific natural-language corrections

The current structured labels say only whether a rep is correct. Descriptions in
the video manifest can guide annotation, but are not validated rep-level
mistake-type targets. A binary classifier cannot learn whether an incorrect rep
needs a depth, symmetry, trunk or foot-placement correction from those labels.
The current API therefore returns `corrections: []` and makes this limitation
explicit in its message.

The next model should be **multi-label**: one rep can have several mistakes.

1. Define a reviewer-approved mistake vocabulary and observable criteria. Annotate
   each rep with explicit positive, negative or unknown labels for every type;
   an unannotated mistake must not silently become a negative example. Link these
   annotations by the existing rep key, and agree any schema extension with the team.
2. Collect varied real webcam reps from independent target users, camera views and
   reference sessions. Add features for each observable mistake; the current
   features do not capture foot placement, heel lift or all arm compensations.
3. Train one logistic/boosted detector per mistake on known labels, with the same
   participant boundaries. Evaluate per-type precision, recall and false alarms
   on real held-out users; tune thresholds using training validation only.
4. Map supported detections to reviewed language templates. This gives grounded,
   predictable wording without another trained language model. An optional LLM
   can later paraphrase the structured findings, constrained to the detected
   mistake and available evidence. It should not invent a correction from a
   binary score or an importance ranking.

Modules are separated into input/calibration (`data.py`), GPT feedback
(`llm_feedback.py`), estimators and inference
(`model.py`), joint-chain attribution (`joint_flags.py`), and evaluation/artifact
creation (`training.py`). Tests cover
calibration label independence and exclusion, training/validation/test separation,
offline/inference feature parity, missing signals, model round-trip, malformed
splits and immutable output.

Validation after demo integration and reference reset: all 34 package tests pass with the optional
dependencies installed, including seven network-free feedback tests and eight
demo integration tests. The 25 existing frontend-pipeline tests and React
production build also pass. On the initial
implementation, 24 existing A2 model
tests and 20 existing gold-feature/pipeline tests passed. The full A2 pipeline
suite ran 102 tests and reported 10 dependency errors in the minimal environment,
including missing MediaPipe metadata; video extraction requires the complete A2
environment. The saved model and prediction CLI were also exercised on real gold
data.
