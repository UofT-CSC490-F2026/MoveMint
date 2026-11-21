# Run-to-run noise: a4-rl-baseline vs a4-rl-baseline-r2

## Eval abort share (no answer line, not truncated), paired by problem

| step | a4-rl-baseline | a4-rl-baseline-r2 | a4-rl-baseline-r2 - a4-rl-baseline (points, 95% CI) | identical samples? |
|--:|--:|--:|--:|:--|
| 0 | 0.366 | 0.366 | +0.0 [+0.0, +0.0] | yes |
| 60 | 0.113 | 0.115 | +0.2 [-1.5, +1.9] | no |
| 120 | 0.209 | 0.170 | -3.9 [-6.4, -1.5] | no |
| 180 | 0.275 | 0.311 | +3.7 [+1.0, +6.4] | no |
| 240 | 0.187 | 0.257 | +7.0 [+4.3, +9.8] | no |

Largest gap after step 0: 7.0 points.

## Training rollouts: no-answer share per 20-step window (same problems and seeds)

| steps | a4-rl-baseline | a4-rl-baseline-r2 | gap (points) |
|:--|--:|--:|--:|
| 0-19 | 0.195 | 0.187 | -0.8 |
| 20-39 | 0.143 | 0.196 | +5.4 |
| 40-59 | 0.154 | 0.207 | +5.3 |
| 60-79 | 0.096 | 0.108 | +1.2 |
| 80-99 | 0.088 | 0.119 | +3.1 |
| 100-119 | 0.155 | 0.165 | +1.0 |
| 120-139 | 0.234 | 0.201 | -3.3 |
| 140-159 | 0.186 | 0.186 | -0.0 |
| 160-179 | 0.229 | 0.252 | +2.3 |
| 180-199 | 0.250 | 0.342 | +9.2 |
| 200-219 | 0.171 | 0.315 | +14.4 |
| 220-239 | 0.179 | 0.279 | +10.1 |
| 240-252 | 0.173 | 0.317 | +14.4 |

## Eval: every compared metric, a4-rl-baseline-r2 - a4-rl-baseline (points, paired bootstrap over problems, 95% CI)

Outcome shares are of all 400 x 8 samples, as in Part 4's mistake table.

| metric | step 60 | step 120 | step 180 | step 240 | largest gap |
|:--|--:|--:|--:|--:|--:|
| 8-sample accuracy | -1.0 [-2.6, +0.6] | +2.6 [+0.9, +4.4] | +0.5 [-1.3, +2.4] | -1.2 [-3.2, +0.8] | 2.6 |
| P(####) | -0.3 [-2.1, +1.4] | +3.8 [+1.3, +6.2] | -3.7 [-6.4, -1.0] | -6.8 [-9.6, -4.1] | 6.8 |
| share: no answer line (abort) | +0.3 [-1.4, +2.0] | -4.0 [-6.4, -1.5] | +3.7 [+1.0, +6.4] | +7.0 [+4.3, +9.8] | 7.0 |
| share: truncated | +0.1 [-0.1, +0.3] | +0.1 [-0.1, +0.3] | +0.0 [+0.0, +0.1] | -0.2 [-0.3, -0.0] | 0.2 |
| share: stopped at an intermediate step | +1.7 [+0.3, +3.1] | -3.1 [-4.7, -1.4] | -1.1 [-2.3, +0.1] | -0.7 [-1.9, +0.5] | 3.1 |
| share: wrong setup | +2.8 [+0.3, +5.3] | +3.1 [+0.5, +5.8] | -0.7 [-3.5, +2.1] | -1.3 [-4.2, +1.5] | 3.1 |
| share: other wrong reasoning | -1.0 [-3.0, +1.0] | +5.8 [+3.9, +7.8] | +3.9 [+2.0, +5.9] | +3.9 [+2.1, +5.8] | 5.8 |
| share: small slips (arithmetic, sign, scale, format) | -2.9 [-4.3, -1.5] | -4.7 [-6.1, -3.4] | -6.3 [-7.8, -4.9] | -7.6 [-9.3, -6.0] | 7.6 |

Levels at step 240 (a4-rl-baseline / a4-rl-baseline-r2): 8-sample accuracy 0.150 / 0.138; P(####) 0.812 / 0.743; share: no answer line (abort) 0.187 / 0.257; share: truncated 0.002 / 0.000; share: stopped at an intermediate step 0.051 / 0.044; share: wrong setup 0.422 / 0.409; share: other wrong reasoning 0.096 / 0.135; share: small slips (arithmetic, sign, scale, format) 0.092 / 0.017

## Training rollouts: shares of wrong rollouts by phase (steps <= 252, same problems and seeds)

| phase | abort (a4-rl-baseline) | abort (a4-rl-baseline-r2) | small slips (a4-rl-baseline) | small slips (a4-rl-baseline-r2) | text/calculator mismatch (a4-rl-baseline) | text/calculator mismatch (a4-rl-baseline-r2) |
|:--|--:|--:|--:|--:|--:|--:|
| 0-59 | 0.182 | 0.222 | 0.070 | 0.066 | 0.051 | 0.051 |
| 60-179 | 0.207 | 0.213 | 0.112 | 0.043 | 0.096 | 0.028 |
| 180-252 | 0.245 | 0.381 | 0.112 | 0.028 | 0.097 | 0.017 |

## Step-0 eval samples identical to a4-rl-baseline-r2 (same SFT checkpoint, problem order and sampling seeds)

| run | identical samples | step-0 accuracy |
|:--|--:|--:|
| a4-rl-baseline | 3200/3200 | 0.019 |
| a4-rl-format | 563/3200 | 0.020 |
| a4-rl-process | 563/3200 | 0.020 |
| a4-rl-combined | 762/3200 | 0.018 |

a4-rl-baseline-r2 step-0 accuracy: 0.019.
