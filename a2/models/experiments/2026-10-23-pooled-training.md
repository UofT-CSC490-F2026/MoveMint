# Training on UI-PRMD and senior YouTube together (2026-10-23)

**Result:** pooling the two senior training videos with UI-PRMD made every model worse on UI-PRMD
CV and did not help it catch senior mistakes, so the default protocol fits on UI-PRMD only and
scores the senior videos in CV. The selected model is `logreg` / `relative_only` with the new
`correct_loo` person reference: UI-PRMD CV balanced accuracy 0.944 ± 0.058, senior test
false-alarm rate 0.27 (3 of 11 correct reps). The gate against the frozen baseline passes. The
main finding is that the current features don't capture the mistakes the senior video shows
(knee collapse, rocking, feet placement, heel lift, uneven weight): the selected model caught 0
of 5 real senior incorrect reps in CV.

Branch: `a2-pipelines-models`. Gold run `gold-20261023T222109Z-9581fa43` (adds IfgTZt6Z_fs and
the AI-generated -jjnRFJg63k to train_pool; splits otherwise carried forward). Plan reviewed
before building: "MoveMint training pipeline proposal" (Claude Doc).

## What changed in the pipeline

| Change | Where | Why |
|---|---|---|
| Experiment configs | `experiment.py`, `configs/*.json` | One file says what a run fits, weights, selects and thresholds; the report stores it |
| `correct_loo` person reference | `reference.py` | Gold's reference is the first 3 usable reps whatever their label. In IfgTZt6Z_fs that was clips 02, 04 and 05, two of them incorrect; in UI-PRMD it is e01, e01_inc, e02. The new reference is up to 3 *other* correct reps of the person, same camera view first |
| Fit on some sources, score all | `train.py` (`train_datasets`) | Every train_pool participant is a CV fold; only `train_datasets` rows are fitted. A source can be measured in CV without being trained on |
| Sample weights | `train.sample_weights` | Each person counts the same, classes are balanced within each source, and each source gets a set share (`source_shares`) |
| No source one-hot by default | config `source_onehot` | In the app every user is a webcam user, so the flag is a constant |
| Per-source CV metrics | `train.cv_by_source`, eval | UI-PRMD balanced accuracy, senior detection and false-alarm rates, and seniors without the AI video, never pooled |
| Selection rule | `train.select_combo` | Best UI-PRMD CV balanced accuracy among `relative_only` combos; a senior false-alarm limit (0.2) switches on at 20 correct senior CV reps (3 today) |
| Threshold policy | config `threshold` | Calibrated on senior correct reps (out-of-fold) once there are 20; 0.5 until then |
| Saved model, card, registry | `registry.py`, `eval --register` | `train.py` saves the selected model; a gate PASS registers it and moves `registry/LATEST` |
| JSON export | `export.py` | logreg and rules_v1 as plain JSON with a reference scorer; a test checks it matches scikit-learn |

`baseline_v1.json` on the frozen baseline's gold run reproduces its predictions to 3e-8 (all
1266 rows) and its selection, so the old protocol is still one command away.

## Experiment

All runs: gold `gold-20261023T222109Z-9581fa43`, `relative_only` features, seed 490, threshold 0.5,
leave-one-participant-out CV over 10 train_pool participants (8 UI-PRMD people, 2 senior videos).
"Senior CV" pools the 9 usable reps of the 2 senior train_pool videos (6 incorrect, 3 correct);
"without AI" drops the AI video (5 incorrect, 2 correct). Test: UI-PRMD s03 and s05, and the 3
correct-only senior videos (11 reps). The decision used CV columns only.

| Variant | Model | UI-PRMD CV BA | Senior CV detection | Senior CV false alarms | Without AI: detection / false alarms | Test UI-PRMD BA | Test senior false alarms |
|---|---|---|---|---|---|---|---|
| **Fit on UI-PRMD (default)** | **logreg** | **0.944 ± 0.058** | 0.17 | 0.33 | 0.00 / 0.50 | 0.73 | **0.27** |
| Fit on UI-PRMD | lightgbm | 0.919 ± 0.075 | 0.50 | 0.33 | 0.40 / 0.50 | 0.73 | 0.27 |
| Fit on UI-PRMD | person_distance | 0.856 ± 0.121 | 0.83 | 0.67 | 0.80 / 1.00 | 0.70 | 0.73 |
| Fit on UI-PRMD, gold reference | logreg | 0.956 ± 0.039 | 0.17 | 0.33 | 0.00 / 0.50 | 0.75 | 0.27 |
| Fit on UI-PRMD, gold reference | person_distance | 0.675 ± 0.228 | 0.67 | 0.00 | 0.80 / 0.00 | 0.60 | 0.09 |
| Pooled, YouTube 50% (`senior_pooled_v1`) | logreg | 0.838 ± 0.141 | 0.33 | 0.33 | 0.20 / 0.50 | 0.70 | 0.73 |
| Pooled, YouTube 50% | lightgbm | 0.912 ± 0.060 | 0.50 | 0.67 | 0.40 / 0.50 | 0.75 | 0.55 |
| Pooled, YouTube 25% | logreg | 0.881 ± 0.134 | 0.33 | 0.33 | 0.20 / 0.50 | 0.72 | 0.73 |
| Pooled, person weights only | logreg | 0.881 ± 0.134 | 0.17 | 0.33 | 0.00 / 0.50 | 0.75 | 0.73 |
| Pooled, unweighted | logreg | 0.900 ± 0.117 | 0.17 | 0.33 | 0.00 / 0.50 | 0.78 | 0.36 |
| Pooled, YouTube 50%, AI video excluded | logreg | 0.725 ± 0.171 | 0.00 | 0.50 | 0.00 / 0.50 | 0.60 | 0.45 |

Reading it:

- **Pooling costs UI-PRMD accuracy and buys nothing on seniors.** Every pooled logreg is 0.04 to
  0.22 below the UI-PRMD-only one, and the more weight the senior reps get, the worse it is. Senior
  detection doesn't improve. With 9 reps from 2 videos, and labels the features can't explain (next
  point), the senior reps act as noise.
- **The features can't see these senior mistakes.** IfgTZt6Z_fs's incorrect reps are rocking to push
  up (02), knee collapse (04), feet too far forward (10), heels lifting (11) and uneven weight (12).
  The model looks at knee range, duration, trunk lean and knee asymmetry relative to the person.
  It scores 02, 04, 10, 11 and 12 as correct with probability 0.79 to 1.00. Knee collapse needs a
  frontal knee-ankle alignment feature, heel lift needs heel landmarks, and rocking needs trunk
  motion before the rise. None of these exist in gold yet.
- **`correct_loo` vs gold reference.** For logreg the two are within noise (0.944 vs 0.956, same
  senior numbers). For the one-class `person_distance` model, which depends most on the reference,
  `correct_loo` lifts UI-PRMD CV from 0.675 to 0.856. It is also the reference the app will
  actually have (calibration reps the user is told to do well), so it stays the default.
- **Two correct reps make a weak reference.** With `correct_loo`, a video with 2 correct reps
  compares each with the other, so one of the pair always looks worse. That is why -w4DXEG-E7M
  and ITv-_BkcrD0 each have 1 of 2 reps flagged on test. IfgTZt6Z_fs's two correct reps differ by
  48° in trunk lean (one with a ball between the knees, one with a band). The app should take at
  least 3 calibration reps.

## Default run

```bash
python -m a2.models.train                 # configs/ui_prmd_trained_v1.json defaults
python -m a2.models.eval --register       # gate vs the frozen baseline; PASS registers the model
python -m a2.models.train --experiment a2/models/configs/senior_pooled_v1.json --no-save-model   # the pooled comparison
```

Selected `logreg` / `relative_only`. Gate PASS: CV balanced accuracy +0.037 over the 8 UI-PRMD
participants both runs scored (3 better, 3 worse, 2 equal), senior test false alarms 0.91 → 0.27.
Largest standardized coefficients (positive = more likely correct): trunk-lean delta −2.09,
duration ratio −1.96, knee-asymmetry delta −1.80.

Senior test false alarms per video: 6ZewaAumizY 1 of 7, -w4DXEG-E7M 1 of 2, ITv-_BkcrD0 1 of 2.

## Caveats

- Senior CV has 9 reps (6 from one real person, 2 from an AI video), so senior CV rates move by
  0.11 to 0.5 per rep. They inform; they don't decide.
- Test numbers were looked at while writing this log, after the protocol was fixed. The choice of
  default was made on the UI-PRMD CV column.
- Senior rep times are whole seconds (see the proposal's risks), which makes the duration ratio
  coarse for seniors.

## Next

1. **Features for the senior mistake types** (biggest gain): frontal knee-over-ankle angle for knee
   collapse, heel height from MediaPipe heel / foot-index landmarks, trunk velocity before
   seat-off for rocking, pelvis side shift for uneven weight. This is a gold change (new columns)
   for the team to agree on.
2. **More senior videos with mistakes**, ideally several people, then re-run
   `senior_pooled_v1`. The 20-correct-rep switches turn on the senior false-alarm limit and the
   senior-calibrated threshold without code changes.
3. **Rep times to a tenth of a second** in the manifest (`00:10:50.400`) and re-mark IfgTZt6Z_fs
   clips 01, 03, 07, 08, 09 (dropped for low pose detection; clip 01's window is 1 s).
