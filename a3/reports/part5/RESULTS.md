# D20 baseline versus combined architecture

| Measure | Baseline | Peri-LN + RRRN |
|---|---:|---:|
| CORE | 0.238619 | 0.244628 |
| Available validation BPB (different protocols) | 0.738546 | 0.743390 |
| Recorded loop minutes | 54.61 | 56.06 |

CORE gain 0.006009 (2.52% relative); 11 task gains, 10 losses, 1 tie.

Baseline: checkpoint validation, configured 41943040 tokens; final: post-training, 20971520 tokens. Not matched BPB protocols.

Both architecture changes toggle together; individual effects and interactions are not identified
One seed; no significance claim
Baseline tokenizer/data hashes and post-eval command not supplied
Baseline actual GPU model not recorded; runtime is descriptive

Peri-LN and RRRN change together. QK normalization and SSSL windows are unchanged. The table establishes the combined observed difference; it cannot allocate credit to each architecture change. All 22 per-task differences are in data/d20_task_comparison.csv.
