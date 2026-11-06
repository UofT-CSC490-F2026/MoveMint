# Frozen three-point scaling prediction

Frozen at 2026-11-06T00:04:03.209363+00:00; fits only d8, d10, d12. Neither d14 nor d20 final scores were used.

**BPB(N) = 0.86354813 × (N / 100,000,000)^(-0.10927421)**

N means transformer-matrix plus output-head parameters. Actual training exposures are approximately D=12N.

| Calibration | Scaling parameters | Actual training tokens | Validation BPB |
|---|---:|---:|---:|
| d8 | 41,943,232 | 503,316,480 | 0.948802 |
| d10 | 70,123,820 | 841,482,240 | 0.899220 |
| d12 | 110,100,912 | 1,321,205,760 | 0.853744 |

| Target | Predicted BPB | Leave-one-out sensitivity range |
|---|---:|---:|
| d14 | 0.817979 | 0.815360–0.822751 |
| d20 | 0.735358 | 0.728900–0.743146 |

The sensitivity range is **not a confidence interval**. Three points leave only one residual degree of freedom. The no-floor power law is a local recipe extrapolation; model size and data both grow. The range excludes important uncertainty from the curve form, seed and evaluation sample. A three-parameter floor fit on three points would have no residual degrees of freedom and is omitted.

Treat d14 as an additional prospective check. If an updated four-point fit is made later, keep this original prediction and label the new one separately. Record prediction error only after final evaluations.
