# Sit-to-stand form analysis

Train a binary **correct / incorrect** classifier using the existing `a2` gold
features. This directory contains the new model code, tests, commands and local
artifacts. It reuses the canonical geometry and baseline functions in
`a2/pipelines/shared/features.py`; it does not change the schemas, datasets,
existing `a2/models` registry, capture demo or AWS deployment.

## Model choice

Start with **regularized logistic regression on per-rep movement features**, and
compare it with a small **gradient-boosted tree classifier**. There are only ten
UI-PRMD participants and relatively few reviewed webcam reps. The existing A2
experiments already favour logistic regression on person-relative features.
A temporal CNN, GRU or transformer is a later experiment when substantially more
independent people and labelled sequences are available. An LLM is not needed
to learn the binary label.

The two candidates here use the same six features: knee range relative to the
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

Training defaults to `a2/data/gold/LATEST`. If no gold exists, first run the existing
`python -m a2.pipelines.gold` in the A2 environment. To pin an input and destination:

```powershell
form-analysis-model/.venv/Scripts/python.exe form-analysis-model/train.py --gold-run a2/data/gold/gold-20261023T222109Z-9581fa43 --output form-analysis-model/artifacts/my-run
```

An existing output directory is refused. Each run saves:

- `model.joblib`: selected estimator, input version and fixed threshold.
- `report.json` / `report.md`: candidate comparison, final test metrics, input
  hashes, dependency versions, calibration keys and participant audit.
- `cv-logistic.csv`, `cv-boosted_trees.csv`, `test.csv`: individual predictions.
- `example-input.json`: a complete input for the prediction command.

The initial trained model is available locally at `artifacts/initial/model.joblib`.
Generated artifacts and the virtual environment are Git-ignored. Use a fresh
output path for a new experiment; no registration or production promotion occurs.

## Evaluation protocol

1. Load frozen `split_v1` participant assignments. Refuse duplicate keys,
   conflicting assignments, unsupported exercise/features and synthetic rows.
2. Keep usable reps with dataset-supplied or explicitly reviewed labels. Exclude
   entire participants whose videos the curated manifest marks as AI-generated.
3. Reserve each participant's first three eligible reps in
   `(recording_id, rep_index)` order as calibration. Recompute the relative
   features using the canonical A2 formulas, without reading correctness labels.
   Those reps are excluded from **both fitting and scoring**, including for
   held-out participants. This is a personalized assessment protocol: a new user
   must also provide a separate calibration set.
4. Leave one training-pool participant out. Fit only UI-PRMD by default; other
   training-pool sources are scored as external CV checks. Median imputation,
   scaling and classifier parameters are learned inside each fitting fold.
   Training weights balance participant contribution and class mass.
5. Select the highest participant-mean balanced accuracy on UI-PRMD CV, with
   logistic regression winning exact ties. Refit only that candidate on the
   UI-PRMD training pool, then score frozen test participants once. The threshold
   stays at 0.5; test scores never choose it or the model.

Missing measurements remain null until fold-local median imputation. A hidden
leg may leave asymmetry unavailable. Reps missing any of the other five features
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
video cannot be passed directly to this classifier. The capture demo is not yet
wired to this new package.

For Python integration, put `form-analysis-model` on the module search path,
load the trusted local artifact with `joblib.load`, and call
`model.predict(rep, calibration)`. Joblib uses pickle; only load trusted model
files, using the saved dependency versions.

Prediction returns correctness, a probability score, plain-language assessment
and, for logistic regression, per-feature contributions to the correct-class log
odds. Negative contributions push toward incorrect, positive toward correct.
Contributions include scaling and can be affected by correlated features. They
are associations in the fitted model, not demonstrated physical mistakes or
causal evidence. Boosted trees currently return no per-rep attribution.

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
Imputed measurements do not generate evidence or flags. Boosted-tree models
return `joint_flagging_status: "unsupported_model"` with empty flags.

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

Modules are separated into input/calibration (`data.py`), estimators and inference
(`model.py`), joint-chain attribution (`joint_flags.py`), and evaluation/artifact
creation (`training.py`). Tests cover
calibration label independence and exclusion, training/validation/test separation,
offline/inference feature parity, missing signals, model round-trip, malformed
splits and immutable output.

Validation after joint flagging: all 14 package tests pass. On the initial
implementation, 24 existing A2 model
tests and 20 existing gold-feature/pipeline tests passed. The full A2 pipeline
suite ran 102 tests and reported 10 dependency errors in the minimal environment,
including missing MediaPipe metadata; video extraction requires the complete A2
environment. The saved model and prediction CLI were also exercised on real gold
data.
