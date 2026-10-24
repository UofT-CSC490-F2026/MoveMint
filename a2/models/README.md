# Sit-to-stand models

Binary correct/incorrect rep classifiers trained on the gold tables
(`a2/pipelines/README.md`, "Gold layer"). One command trains a ladder of models on several
feature sets, picks one by a fixed rule, scores the held-out test participants once, and saves
the selected model with a model card. A second command gates it against the frozen baseline and
registers it. What a run does is set by an **experiment config**, so a new dataset, feature set
or model is a config or registry entry, not a rewrite.

```
gold run ─► experiment config ─► CV, one participant out ─► select on CV ─► refit, test once
                                                                                  │
            export for the app ◄─ registry (model + card) ◄─ eval gate vs baseline ◄┘
```

Current state (2026-10-23): fit on UI-PRMD, score the senior YouTube videos in CV and test.
Selected `logreg` / `relative_only`: UI-PRMD CV balanced accuracy 0.944 ± 0.058, senior test
false alarms 0.27. Pooling the senior videos into training was tried and made things worse; see
`experiments/2026-10-23-pooled-training.md`.

## Quick start

From the repository root, Python 3.12:

```bash
pip install -r requirements.txt
python -m a2.pipelines.gold                 # build gold; writes a2/data/gold/<run>/ and LATEST
python -m a2.models.train                   # default experiment; saves the selected model as a candidate
python -m a2.models.eval --register         # gate vs the frozen baseline; PASS registers the model
python -m a2.models.export --out <path>     # plain-JSON model for the app
python -m unittest discover -s a2/models/tests -v
```

macOS: `brew install libomp`, or `import lightgbm` fails.

## Files

| File | What it does |
|---|---|
| `train.py` | CV, selection, test, report; `python -m a2.models.train` |
| `experiment.py` | The `Experiment` config: defaults, JSON loading, validation |
| `configs/*.json` | Named experiments (below) |
| `reference.py` | Person reference reps and the person-relative features built from them |
| `rules.py`, `one_class.py`, `fitted.py` | `rules_v1`, `person_distance`, and the `FittedModel` wrapper |
| `evaluate.py` | Metric helpers (per participant, pooled rates) |
| `eval.py` | Scores a saved predictions run, compares it with the baseline, gates and registers; `python -m a2.models.eval` |
| `registry.py` | Saves, registers and loads models in `registry/` |
| `export.py` | JSON export and the reference scorer; `python -m a2.models.export` |
| `experiments/` | Dated write-ups of what was tried and why |
| `reports/`, `evals/`, `registry/` | Outputs (never overwritten) |

## Experiments

```bash
python -m a2.models.train --experiment a2/models/configs/senior_pooled_v1.json
python -m a2.models.train --experiment my_config.json --gold-run a2/data/gold/<run> --seed 7
```

A config is JSON; any key left out takes the default in `experiment.py`. Every report stores the
resolved config under `experiment`.

| Config | What it does |
|---|---|
| `ui_prmd_trained_v1.json` (default) | Fit on UI-PRMD. Every train_pool participant, including senior videos, is a CV fold, so senior reps are scored by models that never saw them |
| `senior_pooled_v1.json` | Same, but also fits on the senior train_pool videos (50% of the weight). Re-run when there are more senior videos with mistakes |
| `baseline_v1.json` | The frozen v1 protocol. With `--gold-run a2/data/gold/gold-20261023T034928Z-2c16fa5e` it reproduces report `20261023T035656Z` |

| Key | Meaning |
|---|---|
| `train_datasets` | Sources whose train_pool rows are fitted (`null` = all). Others are still scored in CV |
| `exclude_participants`, `exclude_ai_generated` | Drop participants entirely; the second reads `"ai_generated": true` from the YouTube manifest |
| `reference` | `correct_loo` (default) or `gold`; see "Person reference" |
| `feature_sets`, `models` | Which combos to train (names from `FEATURE_SETS` and `MODELS` in `train.py`) |
| `source_onehot` | Add `source_is_<dataset>` columns (v1 behaviour; off by default) |
| `person_weighting`, `source_shares` | Sample weights; see "Protocol" |
| `selection` | `metric_source`, `eligible_feature_sets`, and the false-alarm limit (`false_alarm_source`, `max_false_alarm`, `min_correct_reps`) |
| `threshold` | `policy` `fixed` or `target_false_alarm`, with `value`, `target`, `source`, `min_correct_reps` |
| `save_model` | Save the selected model to the registry |

Command-line `--seed`, `--train-datasets` and `--target-false-alarm` override the config. The last
one is the v1 option: it calibrates on every correct train_pool rep.

## Models and feature sets

| `model_name` | What it is |
|---|---|
| `rules_v1` | One learned threshold per feature (knee ROM, trunk lean, knee asymmetry, duration). Correct only when every rule passes. A NULL feature skips its rule. |
| `logreg` | Median impute → standardize → L2 logistic regression. Main model. |
| `lightgbm` | Small gradient-boosted trees (200 × 7 leaves), NaN handled natively. Comparison model. |
| `person_distance` | One-class model fit on correct reps only: flags a rep whose largest robust z-distance from typical correct reps is above the 90th percentile of training correct reps. `relative_only` only. |

| Feature set | Columns |
|---|---|
| `raw` | 15 absolute features (angles, speed, trunk lean, asymmetry, duration, jerk) |
| `relative` | `raw` + 6 person-relative ratios and deltas |
| `relative_only` | The 6 person-relative features alone. The only set eligible for release: absolute numbers don't carry over from young lab subjects to seniors on a webcam |

To add a model: add a branch in `fit_model` and a `ModelSpec` in `MODELS` (which feature sets it
runs on, whether its threshold can be calibrated, whether it takes sample weights, and its
simplicity rank for tie-breaks). To add a feature set: add it to `FEATURE_SETS` and
`RULE_FEATURES`. To add a dataset: add a silver adapter; it arrives through gold with its own
`source_dataset`, and per-source metrics pick it up.

## Person reference

The relative features compare a rep with the person's reference reps: knee ROM ratio, duration
ratio, ROM as % of the person's best, trunk-lean delta, knee-asymmetry delta
(`knee_peak_velocity_norm` is per rep). Gold builds them from the person's first 3 usable reps,
without reading labels. When a video demonstrates mistakes, those reps can be incorrect.

`correct_loo` (default) rebuilds them in training: a rep's reference is up to 3 *other* usable
correct reps of the same person, same camera view first, else any view. A rep is never in its own
reference, so correct reps can still be scored. A rep with no other correct rep gets NULL relative
features (`reference_scope` = `none`; the report counts them). This matches the app, where a user's
calibration reps are the reference. Using labels to pick reference reps is the one place a held-out
person's labels are read, and it stands in for "the user was told to do these reps well".

## Protocol

1. **CV**: leave one participant out over every train_pool participant (a YouTube video is one
   participant). Only `train_datasets` rows are fitted. Imputing, scaling, weights, rule
   thresholds and calibrated thresholds are all fitted inside each training fold.
2. **Weights** (`sample_weights`): each rep gets 1 / (reps of its participant); within each source,
   correct and incorrect reps get equal total weight; each source in `source_shares` gets that share
   of the total and unlisted sources split the rest. With weights on, logreg drops
   `class_weight="balanced"` because the weights already balance classes. `person_distance` ignores them.
3. **Metrics per source**, never pooled across sources. Incorrect is the positive class.
   Balanced accuracy is a mean over participants with both labels. Detection (share of incorrect
   reps flagged) and false alarms (share of correct reps flagged) are pooled over reps, because
   senior videos have only a few reps each. `<source>_excl_ai` repeats them without AI-generated videos.
4. **Selection** (`select_combo`): among `eligible_feature_sets`, highest mean CV balanced accuracy on
   `metric_source`, then lower std, then the simpler model. Once `false_alarm_source` has at least
   `min_correct_reps` correct CV reps, combos must also keep its CV false-alarm rate at or below
   `max_false_alarm`. The report's `selection` block says what was applied and why.
5. **Threshold**: logreg and lightgbm use `threshold.value` (0.5) until the threshold source has
   `min_correct_reps` correct CV reps. Then the threshold is set so at most `target` of that
   source's correct reps are flagged: fold k uses the other folds' out-of-fold scores, the final
   model uses all of them. Test reps never set a threshold.
6. **Test**: every combo is refit on the fitted rows of train_pool and scores each test participant
   once. Single-class test sets (the senior videos) report a false-alarm rate.

## Outputs, registry and export

`python -m a2.models.train` writes (existing files are refused):
- `a2/data/gold/predictions/<timestamp>.parquet`: every CV and test prediction (`GoldRepPrediction`),
  one `run_id = <model>-<feature_set>-<timestamp>` per combo;
- `a2/models/reports/<timestamp>.md` / `.json`: per-source CV, the comparison, test results,
  selection, explanations and the experiment config;
- `a2/models/registry/<timestamp>-<model>-<feature_set>/`: `model.joblib`, `model_card.json`
  (status `candidate`; gold run, git commit, package versions, config, training data, metrics,
  explanation) and `export.json` (logreg and rules_v1).

`python -m a2.models.eval --register` finds the model saved for those predictions, records the gate
result in its card, and on PASS sets the status to `registered` and writes its id to
`registry/LATEST`. On FAIL the status is `rejected`. Load a model with
`a2.models.registry.load_model()`; it needs the same package versions it was saved with.

`export.json` is what the app needs to score a rep without scikit-learn: per feature the
impute value, mean, scale and coefficient, plus the intercept and threshold
(`score_export` in `export.py` is the reference implementation, and `tests/test_pipeline.py`
checks it against the fitted model). The app must compute the input features with the same
code as gold (`a2/pipelines/shared/features.py`) and the reference with `reference.py`, from at
least 3 calibration reps.

## Training on AWS

The training workflow (`movemint-<env>-training`, see
[WORKFLOW.md](../infra/WORKFLOW.md#model-training)) runs this train → eval → gate
sequence on Fargate. It uses an accepted cloud gold run, plus the pinned experiment
config, YouTube manifest and frozen baseline. Its outputs and model card stay in S3, and
the run's `SUCCESS.json` records `registered` or `rejected`. This git registry changes
only when someone copies a model in deliberately.

## Evaluate

`a2.models.eval` scores a saved predictions run without refitting anything, so it can't leak test
data, and compares it with the frozen baseline below.

```bash
python -m a2.models.eval                                   # newest predictions vs the frozen baseline
python -m a2.models.eval --predictions a2/data/gold/predictions/<timestamp>.parquet --register
python -m a2.models.eval --no-baseline                     # metrics only, no gate
```

It reads the training report written with the predictions (same timestamp) for the selected combo
and the experiment's headline source (`selection.metric_source`, e.g. `ui_prmd`). Writes
`a2/models/evals/<timestamp>.md` and `.json`:

| Section | What it shows |
|---|---|
| Gate | PASS when the selected combo's mean CV balanced accuracy, over the participants both runs scored, drops by at most 0.02 vs the baseline's selection, and no single-class test false-alarm rate rises |
| CV by source | One table per source (headline first in importance): BA with a participant-bootstrap 95% interval, ROC-AUC, Brier, pooled detection and false-alarm rates; `_excl_ai` without AI videos |
| Test | Test BA for two-label sets; false alarms per single-class set and per video |
| All CV pooled | Every CV participant together, mixing sources; reference only |
| Threshold sweep | For the selected combo, per threshold: headline CV BA and missed incorrect reps, other sources' CV detection and false alarms, test false alarms. Read-only |

With `--register`, the gate result is written into the saved model's card (status `registered`
or `rejected`), and a PASS moves `registry/LATEST`. The eval report names the model and its status.

## Reading the report

- Incorrect is the **positive class** (a flagged rep).
- Lead with CV. Test sets are tiny (2 UI-PRMD people, 11 senior reps); one senior rep moves the
  false-alarm rate by 0.09.
- "Why a rep is flagged" lists rule thresholds, logistic-regression standardized coefficients
  (positive = more likely correct) and LightGBM gain importances.

## Caveats

- UI-PRMD: 10 healthy young subjects; incorrect reps were performed deliberately.
- Senior data: 5 videos, one real person with labelled mistakes, hand-cut rep times in whole seconds.
- The current features don't describe the senior mistake types (knee collapse, rocking, feet
  placement, heel lift, uneven weight); see the experiment log's "Next".
- A person with only 2 correct reps has a 1-rep reference, so one of the pair tends to be flagged.

## Evaluation baseline (hand-off, 2026-10-23)

The current state is a frozen **baseline** for evaluation; the remaining Phase 2 work
(`a2/CLAUDE.md` Steps 8, 10, 12–14) will be measured against it. Branch: `a2-pipelines-models`.

### Start here

| Need | Where |
|---|---|
| Setup | Python 3.12; `pip install -r requirements.txt`; macOS `brew install libomp` (see Install above) |
| Run from the repository root | `python -m a2.pipelines.<module>` / `python -m a2.models.train` |
| Tests (both must pass) | `python -m unittest discover -s a2/pipelines/tests -v` and `... -s a2/models/tests -v` |
| Plan for the remaining work | `a2/CLAUDE.md`, "Phase 2" (written as a step-by-step build guide) |
| Why the schemas look the way they do | `a2/diagrams/README.md` (adopted changes, data notes) |
| Silver and gold details | `a2/pipelines/README.md` ("Silver contract", "Gold layer") |
| Manifest fields a reviewer fills | `review_fields` at the top of `a2/data/sample-raw-data/manifests/youtube.json` |

### Frozen baseline

| Item | Value |
|---|---|
| Gold run | `a2/data/gold/gold-20261023T034928Z-2c16fa5e` |
| Report | `a2/models/reports/20261023T035656Z.md` / `.json` |
| Predictions | `a2/data/gold/predictions/20261023T035656Z.parquet` |
| Splits | `split_v1`, seed 490: UI-PRMD 8 train_pool + 2 test participants; YouTube 3 videos all test |
| Selected model | `logreg` / `relative` |

| Model / features | CV balanced accuracy (8 UI-PRMD participants) | UI-PRMD test | YouTube false-alarm rate (11 correct reps) |
|---|---|---|---|
| logreg / relative (selected) | 0.906 ± 0.098 | 0.70 | 0.91 |
| lightgbm / relative | 0.887 ± 0.114 | 0.80 | 0.64 |
| raw-feature models | 0.61–0.81 | 0.50–0.73 | 1.00 |

**What this baseline shows:** the models separate correct from incorrect reps for UI-PRMD's young
Kinect subjects, but flag most correct senior webcam reps as wrong. Person-relative features help
a little (false alarms 100% → 64–91%). It isn't a working model for seniors yet.

**Check it reproduces** (training is deterministic, so this writes a new report with the same numbers):
```bash
python -m a2.models.train --experiment a2/models/configs/baseline_v1.json --gold-run a2/data/gold/gold-20261023T034928Z-2c16fa5e
```
The committed silver and gold Parquet *are* the baseline inputs. Re-extracting YouTube poses on another
machine (different CPU or MediaPipe build) can shift landmarks slightly, so only re-extract when
adding videos, and then report against the new run.

### Improvement run (2026-10-23)

Same gold run and splits as the frozen baseline; adds the `relative_only` feature set and the
`person_distance` model. Full log: `experiments/2026-10-23-senior-false-alarms.md`.
Report `a2/models/reports/20261023T175540Z.md`; selected `logreg` / `relative_only`.

| Model / features | CV balanced accuracy | UI-PRMD test | YouTube false-alarm rate (11 reps) | YouTube, reps outside the person's baseline (4) |
|---|---|---|---|---|
| logreg / relative (old selection) | 0.906 ± 0.098 | 0.70 | 0.91 | 4 of 4 |
| logreg / relative_only (selected) | 0.956 ± 0.039 | 0.75 | 0.27 | 0 of 4 |
| lightgbm / relative_only | 0.925 ± 0.071 | 0.83 | 0.45 | 3 of 4 |
| person_distance / relative_only | 0.675 ± 0.228 | 0.60 | 0.09 | 1 of 4 |

### Pooled training run (2026-10-23)

Gold `gold-20261023T222109Z-9581fa43` (adds IfgTZt6Z_fs, 5 correct / 7 incorrect senior reps, and the
AI-generated -jjnRFJg63k to train_pool). New pipeline: experiment configs, `correct_loo` reference,
weights, per-source metrics, registry and export. Full log: `experiments/2026-10-23-pooled-training.md`.

| Experiment / model | UI-PRMD CV BA | Senior CV detection (without AI) | UI-PRMD test | Senior test false alarms |
|---|---|---|---|---|
| `ui_prmd_trained_v1`, logreg / relative_only (selected, registered) | 0.944 ± 0.058 | 0 of 5 | 0.73 | 0.27 |
| `senior_pooled_v1`, logreg / relative_only | 0.838 ± 0.141 | 1 of 5 | 0.70 | 0.73 |
| `senior_pooled_v1`, lightgbm / relative_only (its selection) | 0.912 ± 0.060 | 2 of 5 | 0.75 | 0.55 |

### Rules for evaluators
- Lead with CV mean ± std. Test sets are tiny (2 UI-PRMD participants, 3 YouTube videos), and
  test scores have moved by up to 0.3 between reruns during development.
- Don't re-draw splits or retrain on test participants. `python -m a2.pipelines.gold` keeps
  existing roles automatically (it reads `LATEST`). Don't delete the baseline run.
- Senior incorrect reps exist only in train_pool (IfgTZt6Z_fs, -jjnRFJg63k), so senior *detection* is a
  CV number; senior test results are false-alarm rates only.
- Per-view numbers ("Test results by camera view") have 1–7 reps each: a sanity check, not a score.
- Every write refuses to overwrite existing files. Move old outputs aside; don't delete the baseline.

### Evaluating new videos
The raw videos, their `.info.json` files and the MediaPipe model file are **not in git**
(`.gitignore`), so a fresh clone downloads them first.
1. Add a `sources` entry and `clips` entries (fill the `review_fields`) to
   `a2/data/sample-raw-data/manifests/youtube.json`. Reps need reviewed start/end times for now;
   automatic rep counting is Phase 2 Step 10.
2. Run:
```bash
python -m a2.pipelines.youtube --manifest a2/data/sample-raw-data/manifests/youtube.json   # downloads every source video + metadata
mv a2/data/sample-clean-data/youtube /tmp/youtube_silver_$(date +%Y%m%d%H%M%S)              # silver writes refuse to overwrite; never keep a backup inside sample-clean-data (gold reads every folder there as a dataset)
python -m a2.pipelines.youtube_pose --download-model   # re-extracts all clips; downloads the pose model if missing (~2 min)
python -m a2.pipelines.gold                            # new run; existing roles kept; new single-class videos go to test
python -m a2.models.train                              # new report + candidate model
python -m a2.models.eval --register                    # gate vs the baseline; registers on PASS
```

### Known open issues
- Every clip's clip-level `correct` / `status` is still `null`. These are only needed once automatic
  segmentation (Step 10) exists.
- `6ZewaAumizY` reps after 7:52 have no hand-made boundaries.
- `6ZewaAumizY` measured yaw is 15°, labeled `oblique` by the reviewer. The front/oblique cut-off
  (25°) may need lowering to about 12° (Step 9).
- UI-PRMD has no time order between files, so gold's `first_n_reps` baseline can include
  deliberately incorrect reps. Training's `correct_loo` reference avoids this; gold is unchanged.
- `trunk_lean_max_deg` is measured against the camera vertical; webcam tilt isn't corrected
  (`trunk_lean_delta_deg` cancels a constant tilt per person).
- Phase 2 not built yet: person tracking (Step 8), automatic segmentation (10), synthetic mistakes (12),
  UI-PRMD effect sizes and `rules_v2` (13), `isolation_forest` (14; `person_distance` is built).
