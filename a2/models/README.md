# Sit-to-stand models

Binary correct/incorrect rep classifiers trained on the gold tables
(`a2/pipelines/README.md`, "Gold layer"). The model ladder measures whether added
complexity beats a threshold baseline:

| `model_name` | What it is |
|---|---|
| `rules_v1` | One learned threshold per feature (knee ROM, trunk lean, knee asymmetry, duration; the `relative` set uses the baseline ratios). Correct only when every rule passes. A NULL feature skips its rule. |
| `logreg` | Median impute → standardize → L2 logistic regression, balanced class weights, threshold 0.5. Main model. |
| `lightgbm` | Small gradient-boosted trees (200 × 7 leaves), NaN handled natively, threshold 0.5. Comparison model. |

Each runs on two feature sets: `raw` and `relative` (raw + per-person baseline ratios).

## Install

```bash
pip install -r requirements.txt
brew install libomp   # macOS: LightGBM needs OpenMP, or `import lightgbm` fails
```

## Run

```bash
python -m a2.pipelines.gold            # build gold first; writes a2/data/gold/<run>/ and LATEST
python -m a2.models.train              # uses a2/data/gold/LATEST
python -m a2.models.train --gold-run a2/data/gold/<gold_run_id> --seed 490
python -m a2.models.train --train-datasets ui_prmd
python -m unittest discover -s a2/models/tests -v
```

Outputs (existing files are refused):
- `a2/data/gold/predictions/<timestamp>.parquet`: every CV and test prediction
  (`GoldRepPrediction`); one `run_id = <model>-<feature_set>-<timestamp>` per combo.
- `a2/models/reports/<timestamp>.md` and `.json`: the comparison and explanations.

## Protocol

1. **CV**: leave-one-subject-out over `train_pool` participants. All preprocessing and rule
   thresholds are fit inside each training fold.
2. **Selection**: highest mean CV balanced accuracy, lower std breaks ties.
3. **Test**: every combo is refit on all train_pool participants and scores each test
   participant once. Test data is never used for fitting, thresholds or selection.
4. Datasets with only correct reps (YouTube) are test-only and reported as a **false-alarm
   rate** on correct reps, never pooled with UI-PRMD metrics.
5. `source_dataset` becomes a one-hot feature only when two or more datasets are trained on.

## Reading the report

- Incorrect is the **positive class** (a flagged rep). Metrics are computed per participant,
  then shown as mean ± std across participants. ROC-AUC is skipped for a participant with
  only one class.
- With 2 UI-PRMD test participants the test numbers are very noisy; CV over 8 participants is
  the better guide for choosing a model, and the test is the one honest check.
- "Why a rep is flagged" lists the rule thresholds (a shippable config), logistic-regression
  standardized coefficients (positive = more likely correct), and LightGBM gain importances.
  These stand in for mistake labels, which the data doesn't have.

## Caveats

- 10 healthy subjects; incorrect reps were performed deliberately.
- Trained on Kinect (UI-PRMD); deployment is MediaPipe on laptop webcams. The YouTube
  false-alarm rate measures that domain shift and is currently very high.
- No evidence yet that results carry over to older adults.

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
| Gold run | `a2/data/gold/gold-20261023T034928Z-2c16fa5e` (named in `a2/data/gold/LATEST`) |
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
python -m a2.models.train --gold-run a2/data/gold/gold-20261023T034928Z-2c16fa5e
```
The committed silver and gold Parquet *are* the baseline inputs. Re-extracting YouTube poses on another
machine (different CPU or MediaPipe build) can shift landmarks slightly, so only re-extract when
adding videos, and then report against the new run.

### Rules for evaluators
- Lead with CV mean ± std. Test sets are tiny (2 UI-PRMD participants, 3 YouTube videos), and
  test scores have moved by up to 0.3 between reruns during development.
- Don't re-draw splits or retrain on test participants. `python -m a2.pipelines.gold` keeps
  existing roles automatically (it reads `LATEST`). Don't delete the baseline run.
- There are no real incorrect senior reps, so senior results are false-alarm rates only.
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
mv a2/data/sample-clean-data/youtube /tmp/youtube_silver_$(date +%Y%m%d%H%M%S)              # silver writes refuse to overwrite
python -m a2.pipelines.youtube_pose --download-model   # re-extracts all clips; downloads the pose model if missing (~2 min)
python -m a2.pipelines.gold                            # new run; existing roles kept; new single-class videos go to test
python -m a2.models.train                              # new report; compare with the baseline above
```

### Known open issues
- Every clip's clip-level `correct` / `status` is still `null`. These are only needed once automatic
  segmentation (Step 10) exists.
- `6ZewaAumizY` reps after 7:52 have no hand-made boundaries.
- `6ZewaAumizY` measured yaw is 15°, labeled `oblique` by the reviewer. The front/oblique cut-off
  (25°) may need lowering to about 12° (Step 9).
- UI-PRMD has no time order between files, so its `first_n_reps` baseline can include
  deliberately incorrect reps.
- `trunk_lean_max_deg` is measured against the camera vertical; webcam tilt isn't corrected
  (`trunk_lean_delta_deg` cancels a constant tilt per person).
- Phase 2 not built yet: person tracking (Step 8), automatic segmentation (10), synthetic mistakes (12),
  UI-PRMD effect sizes and `rules_v2` (13), one-class models (14).
