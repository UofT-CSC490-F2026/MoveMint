# Form analysis: boosted_trees

Research candidate; threshold = 0.5.

| Evaluation | Model | Source | Reps | Person mean BA | False alarms | Incorrect detection |
|---|---|---|---:|---:|---:|---:|
| CV | logistic | kinecal | 57 | n/a | 0.123 | n/a |
| CV | logistic | ui_prmd | 136 | 0.880 | 0.031 | 0.792 |
| CV | logistic | youtube | 4 | 0.500 | 0.000 | 0.000 |
| CV | boosted_trees | kinecal | 57 | n/a | 0.088 | n/a |
| CV | boosted_trees | ui_prmd | 136 | 0.898 | 0.094 | 0.889 |
| CV | boosted_trees | youtube | 4 | 0.500 | 0.000 | 0.000 |
| Test | boosted_trees | kinecal | 58 | n/a | 0.052 | n/a |
| Test | boosted_trees | kinecal_fallers | 40 | n/a | 0.125 | n/a |
| Test | boosted_trees | ui_prmd | 34 | 0.750 | 0.000 | 0.500 |
| Test | boosted_trees | youtube | 4 | n/a | 0.250 | n/a |

- Ten young UI-PRMD subjects, deliberately incorrect Kinect reps; webcam and senior transfer is unproven.
- Calibration order is a deterministic offline proxy, not guaranteed acquisition order; references may contain incorrect reps.
- Participants with at most three eligible reps supply calibration only and receive no evaluation score.
- Existing test data has been used in prior project experiments; this is not a new independent benchmark.
- No structured mistake-type labels; feature evidence cannot establish a specific correction.
- Probability scores are not calibrated confidence estimates. Tiny per-source test sets have high uncertainty.
