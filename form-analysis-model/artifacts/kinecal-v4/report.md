# Form analysis: logistic

Research candidate; threshold = 0.5.

| Evaluation | Model | Source | Reps | Person mean BA | False alarms | Incorrect detection |
|---|---|---|---:|---:|---:|---:|
| CV | logistic | kinecal | 57 | n/a | 0.105 | n/a |
| CV | logistic | ui_prmd | 136 | 0.895 | 0.036 | 0.825 |
| CV | logistic | youtube | 4 | n/a | n/a | 0.500 |
| Test | logistic | kinecal | 58 | n/a | 0.086 | n/a |
| Test | logistic | kinecal_fallers | 40 | n/a | 0.175 | n/a |
| Test | logistic | ui_prmd | 34 | 0.875 | 0.000 | 0.750 |
| Test | logistic | youtube | 4 | n/a | 0.250 | n/a |

Cohort-assumed-normal flag rates (not verified form errors). Calibration reps are excluded.

| Source | Role | Reps assessed | Classifier flags | Form review | Pace cues | Any review |
|---|---|---:|---:|---:|---:|---:|
| kinecal | test | 58 | 5 | 5 | 4 | 9 |
| kinecal | train_pool | 57 | 4 | 4 | 1 | 5 |
| kinecal_fallers | test | 40 | 7 | 7 | 1 | 8 |

- Ten young UI-PRMD subjects, deliberately incorrect Kinect reps; webcam and senior transfer is unproven.
- References are chosen from labels as a stand-in for a supervised setup session; the app does not check its three reference reps.
- Participants with at most three eligible reps supply calibration only and receive no evaluation score.
- Existing test data has been used in prior project experiments; this is not a new independent benchmark.
- No structured mistake-type labels; feature evidence cannot establish a specific correction.
- Probability scores are not calibrated confidence estimates. Tiny per-source test sets have high uncertainty.
- KINECAL has no form labels: its false-alarm rates are cohort-assumption proxies, not verified errors. Healthy-adult/non-faller and faller datasets are reported separately; the cohort is not exclusively seniors.
- The separate too-fast rule uses a prototype relative-duration tolerance, not a clinically validated speed target; longer duration alone never triggers it.
- Features absent or constant in fitting data cannot learn a detector; replay measurements remain observations. Standing windows and phase events are kinematic proxies, not seat-off or contact measurements.
