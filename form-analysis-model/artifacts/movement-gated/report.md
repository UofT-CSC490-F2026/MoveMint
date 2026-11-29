# Form analysis: logistic

Research candidate; classifier threshold = 0.5 plus range-and-distance acceptance gate.

Metrics below include gate vetoes. Classifier-only metrics and gate settings are in report.json.

| Evaluation | Model | Source | Reps | Person mean BA | False alarms | Incorrect detection |
|---|---|---|---:|---:|---:|---:|
| CV | logistic | kinecal | 57 | n/a | 0.947 | n/a |
| CV | logistic | ui_prmd | 136 | 0.670 | 0.661 | 1.000 |
| CV | logistic | youtube | 4 | n/a | n/a | 1.000 |
| Test | logistic | kinecal | 58 | n/a | 0.966 | n/a |
| Test | logistic | kinecal_fallers | 40 | n/a | 0.950 | n/a |
| Test | logistic | ui_prmd | 34 | 0.571 | 0.857 | 1.000 |
| Test | logistic | youtube | 4 | n/a | 1.000 | n/a |

Cohort-assumed-normal flag rates (not verified form errors). Calibration reps are excluded.

| Source | Role | Reps assessed | Classifier flags | Form review | Pace cues | Any review |
|---|---|---:|---:|---:|---:|---:|
| kinecal | test | 58 | 56 | 56 | 4 | 56 |
| kinecal | train_pool | 57 | 54 | 54 | 1 | 54 |
| kinecal_fallers | test | 40 | 38 | 38 | 1 | 38 |

- Acceptance-gate defaults are prototype tolerances, not validated safety guarantees. Distance thresholds use training-only leave-participant-out scores; test data never calibrates the gate.
- Ten young UI-PRMD subjects, deliberately incorrect Kinect reps; webcam and senior transfer is unproven.
- References are chosen from labels as a stand-in for a supervised setup session; the app does not check its three reference reps.
- Participants with at most three eligible reps supply calibration only and receive no evaluation score.
- Existing test data has been used in prior project experiments; this is not a new independent benchmark.
- No structured mistake-type labels; feature evidence cannot establish a specific correction.
- Probability scores are not calibrated confidence estimates. Tiny per-source test sets have high uncertainty.
- KINECAL has no form labels: its false-alarm rates are cohort-assumption proxies, not verified errors. Healthy-adult/non-faller and faller datasets are reported separately; the cohort is not exclusively seniors.
- The separate too-fast rule uses a prototype relative-duration tolerance, not a clinically validated speed target; longer duration alone never triggers it.
- Features absent or constant in fitting data cannot learn a detector; replay measurements remain observations. Standing windows and phase events are kinematic proxies, not seat-off or contact measurements.
