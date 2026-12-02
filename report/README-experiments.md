# How the Section 4 numbers and figures were produced (2 Dec 2026)

All commands run from `form-analysis-model/` with `requirements.txt` installed (scikit-learn 1.6.1).
Gold run: `data/gold/gold-20261125T190023Z-03547cac`.

| Run | Command | Check |
|---|---|---|
| UI-PRMD labels only | `train.py --features form --no-synthetic --train-sources ui_prmd` | |
| + KINECAL | `train.py --features form --no-synthetic` | matches `artifacts/kinecal-v2` exactly |
| Boosted trees | `train.py --features form --no-synthetic --model boosted_trees` | matches docs/cloud-training-results.md |
| Synthetic weight w | `train.py --features form --synthetic synth3.parquet --synthetic-weight w` (w = 0.1, 0.2, 0.3, 0.5, 0.7) | w = 0.3 matches `artifacts/kinecal-v3` exactly |
| Boosted + synthetic | as above with `--model boosted_trees --synthetic-weight 0.3` | |
| Seeds | `train.py --features form --no-synthetic --seed 1|2|3` | identical results |

`synth3.parquet` is `data/synthetic-train-pool.parquet` filtered to `too_shallow`, `trunk_lean`, `asymmetry`.

Not re-run: `kinecal-v4` and the 38-input models (they need `movement_features.parquet`, which is not in
the gold run in the repo), and the held-out synthetic-fault check (numbers from
`docs/experiments/2026-11-28-landmark-synthetic-faults.md`). Their figures come from the committed
`artifacts/kinecal-v4` and `artifacts/movement-gated` outputs.

For figures, install NumPy, pandas, and Matplotlib, then run from the repository root:

```text
python report/scripts/make_experiment_figures.py . <folder-of-ablation-outputs> report/figures/exp
```

The script also needs the source prediction and gold files named in its header;
installing its dependencies alone does not reproduce the plots without those inputs.
