# Reducing false alarms on senior webcam reps (2026-10-23)

**Result:** a person-relative-only feature set cuts the YouTube false-alarm rate of the selected
model from 0.91 to 0.27 (10 of 11 correct reps flagged → 3 of 11) and also raises UI-PRMD CV
balanced accuracy from 0.906 ± 0.098 to 0.956 ± 0.039. Tuning the threshold on UI-PRMD did not help.
The senior test set is still tiny (11 reps, 3 videos), so treat this as a direction, not a final number.

Branch: `senior-false-alarms`, built on `a2-pipelines-models` at 8cf389b.

## Setup

- Gold run `gold-20261023T034928Z-2c16fa5e` (the frozen baseline's), unchanged. Same `split_v1`
  roles: UI-PRMD s03 and s05 test, 8 UI-PRMD participants in leave-one-subject-out CV, the 3
  YouTube videos test-only.
- Baseline report `a2/models/reports/20261023T035656Z.md`. Re-running it with this branch's
  environment (Python 3.13, the pinned package versions) reproduces it exactly.
- Tests: `a2/models/tests` 8 of 8 pass (5 old, 3 new). `a2/pipelines/tests` 66 of 70 pass; the 4
  failures are in `test_youtube_pose.py` and only because MediaPipe isn't installed in the
  environment used here. No pipeline code was changed.

## Step 1: Diagnose why senior reps are flagged

Medians of usable reps in the gold table:

| Feature | UI-PRMD correct | UI-PRMD incorrect | YouTube (all correct) |
|---|---|---|---|
| `trunk_lean_max_deg` | 26.8 | 46.6 | 51.0 |
| `knee_asymmetry_max_deg` | 5.4 | 10.3 | 23.2 |
| `rep_duration_ms` | 2750 | 3333 | 6000 |
| `knee_peak_velocity_dps` | 285 | 290 | 113 |
| `trunk_lean_delta_deg` | -1.7 | 12.2 | 3.0 |
| `knee_asymmetry_delta_deg` | 0.0 | 4.3 | -0.1 |
| `rep_duration_ratio_to_baseline` | 1.01 | 1.16 | 1.00 |

On every **absolute** feature the models rely on most (trunk lean, knee asymmetry, duration),
correct senior reps look like or worse than UI-PRMD's deliberate mistakes. Causes: seniors move more
slowly, MediaPipe depth is noisier than Kinect (inflating asymmetry), and lean is measured against the
camera's vertical, so camera tilt and an oblique view add to it. On the **person-relative** features,
senior reps look like UI-PRMD correct reps. The `relative` set still contained all 15 absolute
features, so the models kept using them.

## Step 2: Person-relative-only feature set (fix 2)

`a2/models/train.py`: new feature set `relative_only` with only the 6 baseline ratios and deltas
(`knee_rom_ratio_to_baseline`, `rep_duration_ratio_to_baseline`, `knee_peak_velocity_norm`,
`knee_rom_pct_of_person_max`, `trunk_lean_delta_deg`, `knee_asymmetry_delta_deg`).
`rules_v1` on this set uses `RELATIVE_ONLY_RULE_FEATURES` in `rules.py` (ROM ratio, lean delta,
asymmetry delta, duration ratio). This is the a2/CLAUDE.md Phase 2 Step 11 direction. It handles
camera tilt for trunk lean through the per-person delta, not by correcting the landmarks (see
"Not done").

## Step 3: Threshold calibration option (fix 1)

`--target-false-alarm T` (and `run_training(target_false_alarm=T)`): logreg and lightgbm
thresholds are set so that at most a share T of correct train_pool reps is flagged.

- CV fold k's threshold comes from the out-of-fold predictions of the other folds only.
- The test threshold comes from all out-of-fold predictions.
- Test reps never set a threshold (covered by a new test).

The default stays threshold 0.5, so the old command reproduces the old numbers for the 6 original combos.

## Step 4: One-class `person_distance` model (fix 4, partial)

`a2/models/one_class.py`: fit on correct training-fold reps only. For each of the 4 relative rule
features it stores the median and a robust spread (MAD × 1.4826). A rep's score is its largest
robust z-distance, and reps above the 90th percentile of training correct reps are flagged.
It runs on `relative_only` only. With only UI-PRMD to train on, it learns "correct" from young Kinect
subjects. Its value comes later, when correct senior reps can be used for training.

## Step 5: Results

Report `a2/models/reports/20261023T175540Z.md` (default threshold 0.5). Balanced accuracy uses
incorrect as the positive class. CV is mean ± std across 8 participants. UI-PRMD test covers 2
participants. YouTube is the share of 11 correct reps flagged.

| Model / features | CV balanced accuracy | CV ROC-AUC | UI-PRMD test BA | YouTube false alarms |
|---|---|---|---|---|
| **logreg / relative_only (selected)** | **0.956 ± 0.039** | 0.996 | 0.750 | **0.27** |
| lightgbm / relative_only | 0.925 ± 0.071 | 0.992 | 0.825 | 0.45 |
| logreg / relative (old selection) | 0.906 ± 0.098 | 0.983 | 0.700 | 0.91 |
| lightgbm / relative | 0.887 ± 0.114 | 0.961 | 0.800 | 0.64 |
| rules_v1 / relative_only | 0.812 ± 0.143 | 0.958 | 0.600 | 0.64 |
| lightgbm / raw | 0.812 ± 0.175 | 0.953 | 0.500 | 1.00 |
| logreg / raw | 0.800 ± 0.173 | 0.966 | 0.725 | 1.00 |
| rules_v1 / relative | 0.769 ± 0.160 | 0.947 | 0.475 | 1.00 |
| person_distance / relative_only | 0.675 ± 0.228 | 0.853 | 0.600 | 0.09 |
| rules_v1 / raw | 0.606 ± 0.159 | 0.930 | 0.500 | 1.00 |

Selected model, pooled CV confusion: 75 of 80 incorrect reps caught (was 72), 2 of 80 correct reps
flagged (was 7). Its largest logreg coefficients are trunk-lean delta (-2.73), duration ratio (-2.18)
and asymmetry delta (-1.59): more lean, slower and less even than the person's usual rep means more
likely incorrect.

**The fairer senior check.** A person's baseline is their first 3 usable reps, and 7 of the 11
YouTube reps are in their own baseline, so their deltas are near zero by construction. Only 4 reps
(6ZewaAumizY reps 3–6) are outside it:

| Model / features | Flagged, reps outside baseline (4) | Flagged, baseline reps (7) |
|---|---|---|
| logreg / relative (old selection) | 4 | 6 |
| logreg / relative_only (selected) | 0 | 3 |
| lightgbm / relative_only | 3 | 2 |
| person_distance / relative_only | 1 | 0 |

**Threshold calibration did not help.** With `--target-false-alarm 0.1` (report
`20261023T175544Z.md`), logreg / relative_only's threshold rose from 0.50 to 0.74. At 0.5 only 2.5%
of UI-PRMD correct reps were flagged, so allowing 10% loosened it. CV balanced accuracy fell to
0.931 ± 0.079, and YouTube false alarms rose to 0.45. Calibrating on young Kinect subjects can't fix a
senior-webcam shift. The option is kept for when senior training videos exist (Step 13's
leave-one-video-out), and it stays off by default.

## Caveats

- 11 senior reps from 3 videos, all test, and the comparison above was made after looking at them.
  One more video could move the false-alarm rate by 10–30 points.
- The person-relative features assume the person's first reps are done correctly. In deployment
  that is the calibration step. A senior who always leans or always goes too slowly won't be flagged
  for it.
- The UI-PRMD baseline can include deliberately incorrect reps (no time order between files).
- UI-PRMD test numbers come from 2 people (± 0.05–0.13 between them).

## Not done (needs data or tools not available here)

- Fix 3, YouTube person selection and automatic rep segmentation (Steps 8 and 10): needs the raw
  videos (not in git) and MediaPipe.
- Fix 5, synthetic mistakes from senior reps (Step 12): needs the `features_from_signals` refactor
  of `features.py` and more senior videos to be meaningful.
- Correcting trunk lean for camera tilt in `features.py` (Step 9): needs a new gold column, which is
  a schema change for the team. The delta feature covers a constant tilt for now.

## Reproduce

```bash
python -m a2.models.train --gold-run a2/data/gold/gold-20261023T034928Z-2c16fa5e
python -m a2.models.train --gold-run a2/data/gold/gold-20261023T034928Z-2c16fa5e --target-false-alarm 0.1
python -m unittest discover -s a2/models/tests -v
```

Training is deterministic; the report numbers repeat exactly.
