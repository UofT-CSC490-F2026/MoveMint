# Scaling methodology and prediction

## Metric and literature rationale

We fit BPB = a * (N/100M)^(-alpha) by log-log least squares to final-architecture runs d8, d10 and d12, with D approximately 12N, and freeze the d20 prediction before viewing its validation result. d14 is a held-out check, not a fitted observation.

N is nanochat's scaling-parameter count: all transformer-block parameters plus the output language-model head (`transformer_matrices + lm_head`). It excludes input token embeddings, value embeddings and the separate scalar/gating parameter group (including Peri-LN gains). D counts training-token exposures; D approximately 12N uses this same N, rounded to whole global batches.

Bits per byte (BPB) expresses held-out negative log-likelihood per byte of text: BPB = total NLL in nats / (ln(2) * total evaluated bytes). Lower is better. The implementation is nanochat/nanochat/loss_eval.py::evaluate_bpb; zero-byte special tokens are excluded. We use this recorded validation metric to extrapolate next-token loss. All runs share one tokenizer, so on identical text BPB is a fixed rescaling of token cross-entropy: convenient rather than necessary. CORE and paired questions separately assess downstream abilities.

[Kaplan et al. (2020)](https://arxiv.org/abs/2001.08361) report empirical power-law relationships between next-token loss and model size, data and compute, motivating our two-parameter fit.

[Hoffmann et al. (2022), Chinchilla, Section 3.3](https://arxiv.org/pdf/2203.15556) model loss as L(N,D) = E + A/N^alpha + B/D^beta. Three observations cannot determine its five constants; our fixed D/N also prevents separating model and data effects. We therefore estimate a local power law from our own BPB results. If a positive loss floor causes flattening at larger sizes, we expect our no-floor extrapolation to be optimistic: d20's actual BPB should exceed the prediction. This is a testable model-form expectation, not a guaranteed error direction.

The ratio 12 comes from the training recipe, not a measured optimum. For compute comparisons, C approximately 6ND is a leading-order training-FLOP proxy, not measured FLOPs or dollar cost; attention and other operations add overhead. Our fit predicts loss along this recipe.

## Frozen three-point scaling prediction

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

### Discussion: relation to Chinchilla

The Chinchilla approach discussed in lecture jointly models loss in terms of parameters N and training tokens D to choose their allocation under a compute budget ([Hoffmann et al., 2022](https://arxiv.org/abs/2203.15556)). Our US$130 total compute budget supported a small calibration suite plus the final d20 run, rather than a broad grid varying N and D independently. Four calibration sizes were planned, but only d8, d10 and d12 had completed evaluation when we chose to freeze the prediction while d14 was still pending. We retained d14 as a held-out check and deferred d20 evaluation until after freezing. Thus three points reflect the timing of this prediction, not a claim that three runs are sufficient for full scaling analysis. We use a simpler power law because three calibration runs at D approximately 12N cannot determine Chinchilla's five loss constants or separate parameter and data effects. Our prediction therefore evaluates scaling along the chosen recipe; it does not establish a compute-optimal model/token allocation.
