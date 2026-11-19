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
| a4-rl-baseline-r2 | 3 | replicate d20speed; **ran on 4×H100** (H100 80GB HBM3 per W&B metadata; 8×H100 attempt was killed at ~50 min, then unavailable). Same global batch: 4 problems/rank × 4 ranks | e12fd90 | 467 | 467 | completed | 2026-11-13 | 15.26 billed (3.81 h × 4, incl. evals) | 66.09 (metered, team workspace `alessiacodes`; incl. the SFT greedy eval; preempted 8×H100 attempt billed separately, 28.19) | group `part3` | SFT 2.58% (34/1319) ± 0.86 → RL **15.01%** (198/1319) ± 1.93 |
| a4-rl-baseline-r2 eval @466 | 4 | per-problem greedy for paired Part 4 tests (`--eval-only rl --eval-step 466`, 1xH100); first attempt cancelled when the local client disconnected | aa8b979 | — | 466 | completed | 2026-11-17 | 0.55 billed (both attempts) | 2.67 (`alessiacodes`: cancelled 1.00 + completed 1.67) | — | 15.01% (198/1319), same as the run's own final eval |
| a4-rl-baseline-r2 @240 | 4 | not needed after the 2026-11-14 amendment (Part 4 runs are full length; compare at step 420 + final greedy) | e12fd90 | 467 | 240 | dropped | | | | | |
| a4-rl-format | 4 | H4.1, `--reward format`, 4xH100 requested, **ran on 4xH200** (Modal auto-upgrade; W&B metadata), full run (Modal workspace `karkabbage`) | 3bea282 | 467 | 467 | completed (launched 2026-11-14 03:20 EST, detached) | 2026-11-14 | 9.54 billed (2.38 h × 4, incl. evals) | 41.31 (metered, covered by credits; `costs/modal_costs.md`) | group `part4` | **16.91%** (223/1319) ± 2.02 |
| a4-rl-process | 4 | H4.2, `--reward process`, 4xH100 requested, **ran on 4xH200** (Modal auto-upgrade; W&B metadata), full run (Modal workspace `karkabbage`) | 3bea282 | 467 | 467 | completed (launched 2026-11-14 03:20 EST, detached) | 2026-11-14 | 9.94 billed (2.48 h × 4, incl. evals) | 43.04 (metered, covered by credits; `costs/modal_costs.md`) | group `part4` | **15.01%** (198/1319) ± 1.93 |
| a4-rl-combined | 4 | H4.3, `--reward combined`, 4xH100 requested, **ran on 4xH200** (Modal auto-upgrade; W&B metadata), full run (Modal workspace `erinkim16`) | 3bea282 | 467 | 467 | completed (launched 2026-11-14 03:26 EST, detached) | 2026-11-14 | 9.47 billed (2.36 h × 4, incl. evals) | 41.04 (metered, `erinkim16`; Erin's $41.18 is all of Nov 14 incl. $0.15 of A10G smokes) | group `part4` | **16.22%** (214/1319) ± 1.99 |
| a4-rl-stoptoken-smoke-1 | 3 | H3.1 smoke, A10G (requested L4/A10G/L40S), `--extra "--train-stop-token"`; all checklist items pass, `p_stop_*` logged | 4333eac | 467 | 4 | completed | 2026-11-18 | A10G 0.10 billed | 0.16 (metered; `costs/modal_costs.md`) | group `part3-smoke` | 0/32 (smoke) |
| a4-rl-stoptoken | 3 | H3.1, `--train-stop-token`, reward `correct`, 4xH100, `--stop-step 300` (Modal workspace `karkabbage`); compare to a4-rl-baseline-r2 and a4-rl-baseline (threshold 14 points, HYPOTHESES.md amendment 2026-11-18) | 4333eac | 467 | 300 | completed (2.12 h incl. evals) | 2026-11-18 | 8.49 (2.12 h x 4, incl. evals) | 36.90 (metered, `karkabbage`; billed 8.52 H100-h; `costs/modal_costs.md`) | group `part3`, W&B `l1zsz4j5` | 13.12% (173/1319) at step 300; H3.1 inconclusive (aborts -30 at 180, +22 at 300) |
| opd-<teacher> | 5 | H5.1 | | 467 | 240 | planned | | | | | |

## Cost ledger
| Date | Item | $ (actual) | Cumulative $ | Logged by |
|---|---|---|---|---|
| | pretraining so far | | | |
| 2026-11-14 | `karkabbage` workspace: a4-rl-format 41.31, a4-rl-process 43.04, A10G smoke 0.12 (`modal_costs.py`) | 84.47 | | karkabbage |
| 2026-11-13 | `alessiacodes` (team) workspace, `movemint-a4-rl`: a4-rl-baseline-r2 66.09, preempted 8×H100 attempt 28.19, L4 smoke 0.17 | 94.45 | | karkabbage (from Erin's export) |
| 2026-11-14 | `erinkim16` workspace: a4-rl-combined 41.04, A10G smokes 0.15 | 41.19 | | erinkim16 |
| 2026-11-17 | `alessiacodes`: baseline re-eval @466 (cancelled 1.00 + completed 1.67) | 2.67 | | karkabbage (from Erin's export) |
| 2026-11-18 | `karkabbage` workspace: a4-rl-stoptoken 36.90, A10G smoke 0.16 (`modal_costs.py`, pulled 2026-11-19) | 37.06 | | karkabbage |
| | **Parts 3–4 RL total** (`movemint-a4-rl`, all workspaces) | **259.84** | | `costs/modal_costs.md` |
| | **All A4 compute since 2026-11-11** (every part, all three workspaces; metered, before credits) | **476.56** | | over the $300 cap, within the $500 credits |

## Hand-off notes (newest first)
- 2026-11-13 analyst → engineer: Part 3 analysis in `figures/summary.md` and `FINDINGS.md`; Part 4 rewards `format`, `process`, `combined` are in `gsm8k_rewards.py` with tests; hypotheses H4.1–H4.3 in `HYPOTHESES.md` (commit and push before launching). Runs need the user's OK.
- YYYY-MM-DD role → role: what's ready, where (volume path / `modal volume get …`), what's blocked.
