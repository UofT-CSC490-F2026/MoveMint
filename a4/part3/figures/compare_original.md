# Our run vs Karpathy's d20speed

In-training eval: 400 test problems, temp 1.0. Karpathy's values are digitised from a screenshot.

|   step |   ours pass@1 |   ours pass@1 SE |   Karpathy pass@1 |   ours pass@8 |   ours pass@8 SE |   Karpathy pass@8 |
|-------:|--------------:|-----------------:|------------------:|--------------:|-----------------:|------------------:|
|      0 |         0.013 |            0.006 |             0.023 |         0.117 |            0.016 |             0.148 |
|     60 |         0.095 |            0.015 |             0.030 |         0.297 |            0.023 |             0.165 |
|    120 |         0.117 |            0.016 |             0.037 |         0.333 |            0.024 |             0.192 |
|    180 |         0.113 |            0.016 |             0.050 |         0.292 |            0.023 |             0.207 |
|    240 |         0.145 |            0.018 |             0.050 |         0.328 |            0.023 |             0.202 |
|    300 |         0.152 |            0.018 |             0.052 |         0.328 |            0.023 |             0.190 |
|    360 |         0.140 |            0.017 |             0.055 |         0.323 |            0.023 |             0.202 |
|    420 |         0.140 |            0.017 |             0.062 |         0.335 |            0.024 |             0.210 |

Mean training reward, steps 0-19 vs 447-466: ours 0.153 -> 0.228; Karpathy (smoothed) 0.018 -> 0.055.

## Paired test on the fixed eval set (per-problem accuracy over 8 samples, bootstrap over problems)

| comparison | mean difference | 95% CI | problems better / worse / same |
|---|---|---|---|
| step 0 -> 240 | +0.119 | [+0.095, +0.143] | 127 / 17 / 256 |
| step 0 -> 420 | +0.133 | [+0.107, +0.159] | 131 / 14 / 255 |

The greedy full-test eval (chat_eval) only prints totals, so it cannot be paired without re-running it with per-problem output.
