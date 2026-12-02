# Synthetic faults and joint-flag check (2026-11-22)

Dated record. Paths have since moved: `a2/models/augment.py` → `data_pipeline/synthetic.py`,
`a2/pipelines/` → `data_pipeline/`, `a2/data/` → `data/`. The deployed recipe is in the final report.

Branch `final-proj-synthetic-data` (from `final-proj-form-analysis-model` at 3f8ce74).
Gold `gold-20261023T222109Z-9581fa43`, silver `a2/data/sample-clean-data`, seed 490.

## What was added

- `a2/pipelines/shared/features.py`: `rep_signals(frames)` and
  `features_from_signals(signals, duration_ms)` split out of `compute_rep_features`.
  Recomputing all 225 gold reps gives identical values and key order to before.
- `a2/models/augment.py`: makes faulty reps from correct, non-calibration reps by changing
  the smoothed signals, then re-measuring with `features_from_signals` (Step 12 ranges):
  - `too_shallow`: knee, hip and pelvis-height excursion kept at 0.55-0.80
  - `too_fast`: time compressed to 0.40-0.65 of the original
  - `trunk_lean`: +15-30 deg of lean, weighted by knee bend (most at the deepest bend);
    the hip angle closes by the same amount
  - `asymmetry`: one knee bends 10-20 deg less at the bottom (asymmetry +m, knee mean +m/2);
    skipped for one-leg (side-view) reps
  Output is gold `rep_features` shape with relative features NULL, plus
  `label_source="synthetic"`, `synthetic_fault`, `magnitude`, `source_rep_id`,
  `source_recording_id`, `source_rep_index`, `synthetic_version`.
- `form-analysis-model/form_analysis/synthetic.py`: loads synthetic rows, rebuilds relative
  features from the person's real calibration reps, filters to a fold's training people,
  and scores flags through the real `FormModel.predict` path.
- `form-analysis-model/train.py --synthetic PATH`: training-only opt-in. Synthetic reps join
  each fold's fit only for that fold's training people, and are never scored or used for
  model selection. `load_gold` still rejects synthetic rows.
- `form-analysis-model/check_flags.py`: leave-one-person-out flag check.

Median change from the source rep (680 reps from 85 sources, train_pool + test):

| fault | Δ knee ROM | Δ hip ROM | Δ duration ms | Δ trunk lean | Δ knee asym. max | Δ velocity norm |
|---|---:|---:|---:|---:|---:|---:|
| asymmetry | -7.5 | 0 | 0 | 0 | +12.4 | 0 |
| too_fast | 0 | 0 | -1370 | 0 | 0 | 0 |
| too_shallow | -31.3 | -30.1 | 0 | 0 | 0 | 0 |
| trunk_lean | 0 | +22.2 | 0 | +20.2 | 0 | 0 |

Only 5 senior (YouTube) correct reps are eligible sources after calibration and the AI
exclusion, so 40 of 680 synthetic reps are senior.

## Commands

```bash
python -m a2.models.augment --roles train_pool test --output a2/data/synthetic/all.parquet
python -m a2.models.augment --output a2/data/synthetic/train.parquet   # train_pool only
cd form-analysis-model
python check_flags.py --synthetic ../a2/data/synthetic/all.parquet --output artifacts/flags-real
python check_flags.py --synthetic ../a2/data/synthetic/all.parquet \
    --train-synthetic ../a2/data/synthetic/train.parquet --output artifacts/flags-synth
python train.py --synthetic ../a2/data/synthetic/train.parquet --output artifacts/with-synthetic
```

## Results

**Current model (real UI-PRMD only).** Each person's synthetic reps are scored by a model
fitted without them.

| fault | n | detected | top flag right, if detected | any flag right, if detected |
|---|---:|---:|---:|---:|
| trunk_lean | 170 | 0.82 | 0.94 | 0.99 |
| asymmetry | 170 | 0.59 | 0.92 | 0.99 |
| too_shallow | 170 | 0.05 | 1.00 | 1.00 |
| too_fast | 170 | 0.00 | n/a | n/a |

When it fires on lean or asymmetry, the flag names the right fault more than 9 times in 10.
It almost never detects shallow or fast reps. In UI-PRMD, the incorrect reps are **slower**
(median duration ratio 1.21 vs 1.01) and **not shallower** (ROM ratio 1.00 vs 0.98). So the
model learned that a shorter rep looks more correct (duration coefficient -2.0 toward
correct), and its two ROM coefficients cancel (-0.48 and +0.53).

**With synthetic training (train_pool synthetic, fold-local).**

| fault | detected | top flag right, if detected |
|---|---:|---:|
| too_fast | 0.89 | 1.00 |
| too_shallow | 0.90 | 0.94 |
| asymmetry | 0.95 | 0.94 |
| trunk_lean | 0.81 | 0.96 |

Real-data cost (`train.py`, real reps scored only):

| run | selected | UI-PRMD CV BA (logistic) | UI-PRMD test BA | YouTube CV false alarms (n=4) |
|---|---|---:|---:|---:|
| real only | logistic | 0.950 | 0.799 | 0/1 |
| + synthetic, all 4 faults | boosted_trees | 0.820 (trees 0.825) | 0.764 | 1/1 |
| + synthetic, no too_fast | logistic | 0.870 | 0.760 | 1/1 |

## Takeaways

1. Flags are trustworthy for **trunk lean and knee asymmetry** on the current model:
   when one of those is the top flag, it matches the injected fault 92-94% of the time.
   That is evidence for allowing a corrective cue for those two groups.
2. The current model **cannot catch shallow or rushed reps**: it was never shown one.
   Its knee-range and duration flags say nothing yet.
3. Adding synthetic reps teaches all four faults with correct flags, but costs real
   UI-PRMD accuracy, and "too fast" conflicts with UI-PRMD's "too slow" mistakes in a linear
   model (both directions are wrong). Options: down-weight synthetic reps, use
   |log duration ratio| as the duration feature, or keep a separate rule for speed.
4. Senior coverage is thin (5 source reps). More correct senior reps directly add
   senior synthetic data.

## Update: `--synthetic-weight` (same day)

`train.py --synthetic-weight W` (and `check_flags.py --synthetic-weight W`) fixes the share
of the incorrect class's training weight held by synthetic reps at W; real mistakes keep
1 - W, and the classes stay balanced. Without it, synthetic reps held about 88%.

| W | selected | UI-PRMD CV BA | UI-PRMD test BA | UI-PRMD test false alarms | fast | shallow | asym. | lean |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| real only | logistic | 0.950 | 0.799 | 0.125 | 0.00 | 0.05 | 0.59 | 0.82 |
| 0.1 | logistic | 0.890 | 0.729 | 0.375 | 0.15 | 0.55 | 0.91 | 0.90 |
| 0.2 | logistic | 0.869 | 0.729 | 0.375 | 0.42 | 0.71 | 0.93 | 0.90 |
| 0.3 | logistic | 0.869 | 0.729 | 0.375 | 0.64 | 0.83 | 0.94 | 0.88 |
| 0.5 | logistic | 0.847 | 0.729 | 0.375 | 0.85 | 0.87 | 0.94 | 0.88 |
| default (~0.88) | boosted_trees | 0.825 | 0.764 | 0.250 | 0.89 | 0.90 | 0.95 | 0.81 |

(fault columns: synthetic detection rate, LOPO; top flag is right 94-99% when detected,
except too_fast at W <= 0.2.) Capping the weight keeps logistic regression selected (so
joint flags keep working) and recovers some CV accuracy, but real test false alarms triple
at every W. The cost is not only dilution: teaching "shorter or shallower = wrong" makes
normal rep-to-rep variation in real correct reps look like a fault. Not ready as a default.
