# RUNS.md — A4 run registry + Modal cost ledger

Single source of truth for runs and money. The engineer updates it at launch, stop, finish and kill.
Costs come from Modal's usage page (not estimates) once a run ends.
**Budget: target ≤ $250 total, hard cap $300** (of $500 credits). See CLAUDE.md §4.

## Calibration (fill after the H100 smoke test)
| Quantity | Value | Source |
|---|---|---|
| RL sec/step (steady state, default config, 8×H100) | ? | first full run `rl.log` (L4 smoke ≠ H100 timing) |
| In-training eval (400 problems × 8 samples), minutes | ? | smoke |
| Full 467-step RL run, est. H100-h / $ | ? / ? | formula in CLAUDE.md §4 |
| Step-240 run, est. H100-h / $ | ? / ? | |
| SFT run, H100-h / $ | ? / ? | |
| Greedy GSM8K full-test eval, minutes | ? | |

## Runs
| Run | Part | Purpose / hypothesis ID | Commit | SFT step | Stop step | Status | Started | H100-h | $ | W&B | Final eval (greedy, 1319) ± CI |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a4-baseline-d20-s42-r2 | pretrain | baseline pretraining | | — | 4980 | completed (used by SFT) | | | | | — |
| a4-d20-sft-compare-s42-original | 2 | SFT, default mix; **Part 3 start point** | | 467 | 467 | completed | | | | team CoreWeave W&B | GSM8K first-128: 0.0% → 2.3% (full eval todo) |
| a4-rl-smoke-* | 3 | L4 smoke (4 steps, `--num-steps`) | | 467 | 4 | planned | | | | | — |
| a4-rl-baseline | 3 | replicate d20speed (8×H100) | | 467 | 467 | planned | | | | | |
| rl-combined | 4 | all new rewards | | 467 | 240 | planned | | | | | |
| rl-<reward-a> | 4 | reward A alone | | 467 | 240 | planned | | | | | |
| rl-<reward-b> | 4 | reward B alone | | 467 | 240 | planned | | | | | |
| opd-<teacher> | 5 | H5.1 | | 467 | 240 | planned | | | | | |

## Cost ledger
| Date | Item | $ (actual) | Cumulative $ | Logged by |
|---|---|---|---|---|
| | pretraining so far | | | |

## Hand-off notes (newest first)
- YYYY-MM-DD role → role: what's ready, where (volume path / `modal volume get …`), what's blocked.
