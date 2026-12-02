# Cloud training results (dev, 2026-11-28)

These are the first cloud runs, with the earlier five-input recipe (no synthetic faults). The app now
runs kinecal-v4 ([form-analysis-model/README.md](../form-analysis-model/README.md)).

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

## Experiment: boosted trees vs logistic (`train-exp-boosted`)

Same gold run (`gold-sts-004`) and recipe; only `--model boosted_trees` changes. The gate is
against `train-sts-004` (logistic). Result: **rejected**.

| Split | Source | Logistic | Boosted trees |
|---|---|---:|---:|
| CV | UI-PRMD person mean BA | **0.912** | 0.883 |
| CV | UI-PRMD false alarms | **0.000** | 0.071 |
| CV | KINECAL false alarms | **0.035** | 0.105 |
| Test | UI-PRMD person mean BA | **0.750** | 0.725 |
| Test | UI-PRMD incorrect detection | **0.500** | 0.450 |
| Test | KINECAL false alarms | **0.052** | 0.086 |
| Test | KINECAL fallers false alarms | 0.125 | **0.100** |
| Test | YouTube false alarms (4 reps) | **0.000** | 1.000 |

Gate reason: `youtube false_alarm_rate 1.0 vs baseline 0.0 (tolerance 0.05)`. The other metrics
stay within ±0.05, but boosted trees is worse on almost every one, and it flags every correct
senior YouTube rep. With 193 fitted reps, the simpler linear model generalizes better and transfers
better to seniors, which supports keeping logistic as the app's model. This is the first gate rejection in a
real run: the record is `rejected`, so `promote` refuses it.

## What this shows

- The cloud pipeline is reproducible, and the gate passes an unchanged model and rejects a worse one.
- Test sets are small (4 YouTube and 34 UI-PRMD test reps, from 3 and 2 people): one YouTube rep moves
  its rate by 0.25, which is why results are reported per source and per person.

The follow-up experiments (A2 baseline ladder, fitting KINECAL as correct, logistic vs boosted trees,
synthetic-fault weight, number of inputs) are in the final report's Experiments section; the per-run
reports are in `form-analysis-model/artifacts/*/report.md`.
