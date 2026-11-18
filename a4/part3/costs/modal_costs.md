# Modal costs per run (metered, from `modal billing report`)

Sources: modal_costs_alessiacodes.csv, modal_costs_erinkim16.csv, modal_costs_karkabbage.csv. Metered cost before credits; GPU-hours = GPU cost / list rate. Regenerate with `python modal_costs.py --combine`.

| run           | workspace   | gpu   |   gpu_hours |   total_usd |
|:--------------|:------------|:------|------------:|------------:|
| a4-rl-format  | karkabbage  | H100  |        9.54 |       41.31 |
| a4-rl-process | karkabbage  | H100  |        9.94 |       43.04 |

Apps not matched to a run (smoke tests, evals, aborted launches):

| workspace    |   apps |   total_usd |
|:-------------|-------:|------------:|
| alessiacodes |     46 |      372.76 |
| erinkim16    |     19 |      101.57 |
| karkabbage   |      1 |        0.12 |

**Total: $558.80** (runs $84.35, other $474.45).
