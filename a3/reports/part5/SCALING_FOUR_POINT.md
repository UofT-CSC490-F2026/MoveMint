# Scaling prediction from all four calibration runs

Frozen before launching d20 BPB/CORE evaluation; no d20 metrics used

Frozen: 2026-11-06T02:32:18.156272+00:00

BPB = 0.86305044 * (N/100M)^(-0.11031460); fitted on d8/d10/d12/d14 at D approximately 12N.

**d20 prediction: 0.733810 BPB.** LOO sensitivity 0.731099–0.735358, not a confidence interval.

N = transformer-block + output-head parameters; excludes input/value embeddings and the separate scalar/gating group. The four-point fit has two residual degrees of freedom and does not identify independent N and D effects.

The default analysis includes every calibration size: d8, d10, d12 and d14. Actual d20 BPB: 0.743390; actual-minus-predicted +0.009580; absolute relative error 1.29%. D20 is excluded from fitting. Its observation lies above the LOO sensitivity range. The report uses scaling_four_point.tex.
