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
