# Modal costs per run (metered, from `modal billing report`)

Sources: modal_costs_alessiacodes.csv, modal_costs_erinkim16.csv, modal_costs_karkabbage.csv. Metered cost before credits; GPU-hours = GPU cost / list rate. Regenerate with `python modal_costs.py --combine`.

| run               | workspace    | gpu   |   gpu_hours |   total_usd |
|:------------------|:-------------|:------|------------:|------------:|
| a4-rl-baseline-r2 | alessiacodes | H100  |       15.26 |       66.09 |
| a4-rl-combined    | erinkim16    | H100  |        9.47 |       41.04 |
| a4-rl-format      | karkabbage   | H100  |        9.54 |       41.31 |
| a4-rl-process     | karkabbage   | H100  |        9.94 |       43.04 |

Apps not matched to a run (smoke tests, evals, aborted launches):

| workspace    |   apps |   total_usd |
|:-------------|-------:|------------:|
| alessiacodes |     45 |      306.67 |
| erinkim16    |     18 |       60.53 |
| karkabbage   |      1 |        0.12 |

**Total: $558.80** (runs $191.48, other $367.32), every app in each workspace's export, including work for other assignments.

**A4 only** (apps starting on or after 2026-11-11, the A4 pretraining launch): $439.50; of which `movemint-a4-rl` (Parts 3-4): $222.78.
