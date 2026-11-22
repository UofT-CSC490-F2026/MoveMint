# Form analysis: logistic

Research candidate; threshold = 0.5.

| Evaluation | Model | Source | Reps | Person mean BA | False alarms | Incorrect detection |
|---|---|---|---:|---:|---:|---:|
| CV | logistic | ui_prmd | 136 | 0.950 | 0.031 | 0.931 |
| CV | logistic | youtube | 4 | 0.500 | 0.000 | 0.000 |
| CV | boosted_trees | ui_prmd | 136 | 0.925 | 0.094 | 0.944 |
| CV | boosted_trees | youtube | 4 | 0.667 | 0.000 | 0.333 |
| Test | logistic | ui_prmd | 34 | 0.799 | 0.125 | 0.722 |
| Test | logistic | youtube | 4 | n/a | 0.000 | n/a |

- Ten young UI-PRMD subjects, deliberately incorrect Kinect reps; webcam and senior transfer is unproven.
- Calibration order is a deterministic offline proxy, not guaranteed acquisition order; references may contain incorrect reps.
- Participants with at most three eligible reps supply calibration only and receive no evaluation score.
- Existing test data has been used in prior project experiments; this is not a new independent benchmark.
- No structured mistake-type labels; feature evidence cannot establish a specific correction.
- Probability scores are not calibrated confidence estimates. Tiny per-source test sets have high uncertainty.
