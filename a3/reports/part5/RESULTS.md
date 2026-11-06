# D20 baseline versus combined architecture

| Measure | Baseline | Peri-LN + RRRN |
|---|---:|---:|
| Training GPUs (requested / actual) | 8xH100 / 8xH200 | 8xH100 / 8xH200 |
| CORE | 0.238619 | 0.244628 |
| Validation BPB (matched post-training eval) | 0.741233 | 0.743390 |
| Recorded loop minutes | 54.61 | 56.06 |

CORE gain 0.006009 (2.52% relative); 11 task gains, 10 losses, 1 tie.

Both: post-training scripts.base_eval on 20971520 validation tokens, 1xH100, device batch 16.

Both runs requested 8xH100 and ran on 8xH200: final per data/final_training_manifest.json, baseline per data/baseline-d20/training_hardware.json (W&B system hardware).

Both runs trained on 8xH200 (requested 8xH100); one run each, so the time difference is a descriptive overhead estimate.

Both architecture changes toggle together; individual effects and interactions are not identified
One seed; no significance claim

Peri-LN and RRRN change together. QK normalization and SSSL windows are unchanged. The table establishes the combined observed difference; it cannot allocate credit to each architecture change. All 22 per-task differences are in data/d20_task_comparison.csv.
