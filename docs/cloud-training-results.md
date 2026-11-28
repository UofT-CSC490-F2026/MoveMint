# Cloud training results (dev, 2026-11-28)

Four sit-to-stand chains ran in dev (`us-east-2`). Each one trains `form-analysis-model`'s logistic
model (`form_without_duration_v1`, threshold 0.5) on an accepted gold run, then gates it against the
previous run. Source: each run's `runs/<run_id>/SUCCESS.json` and `training/report.md` in the dev
cleaned bucket.

## Runs

| Run | What changed | Gold run | Baseline | Gate | Model SHA-256 |
|---|---|---|---|---|---|
| `train-sts-001` | first cloud run (laptop chain) | `gold-…144340Z-6b3d0f7d` | none | not gated | `8eda78ed…` |
| `train-sts-002` | parent state machine (`chain-sts-002`) | `gold-…163820Z-6b3d0f7d` | `train-sts-001` | registered | `8eda78ed…` |
| `train-sts-003` | UI-PRMD read from the S3 seed, not git | `gold-…171031Z-6b3d0f7d` | `train-sts-002` | registered | `8eda78ed…` |
| `train-sts-004` | YouTube read from the S3 seed | `gold-…181614Z-540554fd` | `train-sts-003` | registered | `8eda78ed…` |

**All four models are byte-identical.** The input data is the same in every run, so this was
expected, and it shows three things:
- Training is deterministic end to end.
- The S3 seeds of UI-PRMD and YouTube produce the same gold features as the git copies.
- Moving the chain into Step Functions changed nothing about the model.

Verify-by-retrain checks the same property within each run.

## Metrics (identical in every run)

Fitted on 193 reps (UI-PRMD 136, KINECAL 57); 136 test reps.

| Split | Source | Reps | Person mean BA | False alarms | Incorrect detection |
|---|---|---:|---:|---:|---:|
| CV | KINECAL | 57 | n/a | 0.035 | n/a |
| CV | UI-PRMD | 136 | 0.912 | 0.000 | 0.825 |
| CV | YouTube | 4 | n/a | n/a | 0.500 |
| Test | KINECAL | 58 | n/a | 0.052 | n/a |
| Test | KINECAL fallers | 40 | n/a | 0.125 | n/a |
| Test | UI-PRMD | 34 | 0.750 | 0.000 | 0.500 |
| Test | YouTube | 4 | n/a | 0.000 | n/a |

KINECAL has no form labels. Its false-alarm rates assume every rep is correct, so they are cohort
proxies, not verified errors.

## What this does and doesn't show

- **Shows:** the cloud pipeline is reproducible, and the gate passes an unchanged model (a regression check).
- **Doesn't show:** model improvement. Every gate compared a model with itself, so the gate has not yet
  rejected a worse model in a real run; only the unit test (`test_promote_copies_only_registered_runs`)
  exercises rejection.
- **Small test sets:** 4 YouTube and 34 UI-PRMD test reps, from 3 and 2 people. One rep moves the
  YouTube rate by 0.25, which is larger than the ±0.05 tolerance.

## Next experiments

1. **Stronger baseline:** run `--model boosted_trees` on the same gold run and report it beside
   logistic. Compare both with A2's frozen ladder result (`a2/models/README.md`, "Evaluation baseline").
   That way the comparison is against a competing method, not only the previous run.
2. **Ablations** using the recipe options `workflow run` already passes through, each one its own
   run ID on the same gold run:
   - `--train-sources ui_prmd` vs `ui_prmd kinecal`;
   - `--fit-assumed-normal` on vs off;
   - `--seed` (3 seeds) to measure variance.

   The worker also accepts `feature_set` (`form` vs `movement`), but `workflow.py` doesn't expose it
   yet. Synthetic faults aren't in the cloud recipe.
3. **A gate rejection in dev:** train on a deliberately degraded source and confirm the run is
   recorded as `rejected`.
4. **New data:** more YouTube senior clips (Phase 2), which also makes the YouTube test rate meaningful.
