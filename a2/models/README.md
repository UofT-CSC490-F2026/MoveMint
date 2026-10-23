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
- UI-PRMD silver leg landmarks look wrong when seated, which inflates `pelvis_rise_m` and
  `jerk_norm` (see `a2/diagrams/README.md`, data notes).
- No evidence yet that results carry over to older adults.
