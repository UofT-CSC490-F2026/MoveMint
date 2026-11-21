# Pure-SDPO stability pilots: preregistered plan

These follow the failed initial experiment; they do not replace its original
hypothesis or results. Every pilot starts from original + UltraChat + OpenMath
SFT step 1,123. **No RL loss is used (`rl_weight=0`).** Binary correctness only
selects peer solutions and measures performance.

Common configuration: 15 optimizer batches maximum, 16 questions per batch,
16 attempts per question, one H100 per pilot, seed 42, 256 generated tokens,
positive “Correct solution” feedback, gradient norm cap 1. All initial learning
rates are reduced 10x from the failed run; auxiliary gate rates receive another
10x reduction. Keep the original 467-step LR horizon so a short run does not
artificially decay its learning rate to zero.

| Pilot | Teacher | Attempts included in distillation |
| --- | --- | --- |
| Conservative | Current student, stop-gradient | Failed attempts with a peer |
| EMA | EMA teacher, decay 0.95 | Failed attempts with a peer |
| Successes | Current student, stop-gradient | Failures with a peer and successes conditioned on their own solution |
| EMA + successes | EMA teacher, decay 0.95 | Failures and successes |

This 2x2 comparison isolates the effects of EMA and successful-attempt
supervision under common conservative optimization. It does not independently
identify the effects of each common optimization/prompt change.

Use the same last 64 questions of nanochat's seed-42 shuffled GSM8K training set
for validation, excluding them from every SDPO rollout. They may have appeared
in SFT: this is a holdout from SDPO training, not a pristine unseen benchmark.
Do not evaluate the GSM8K test set during these pilots. Evaluate before training
and every five batches. Stop a pilot if validation accuracy drops by at least
12.5 percentage points (8/64) from its initial value. Save the stopped/final
student and optimizer; also save the EMA teacher where applicable.

Prediction: conservative optimization will avoid the earlier catastrophic drop.
EMA and inclusion of successful attempts should improve stability; the combined
variant should perform best or tie, although 64-question scores and 15 batches
are too small to establish a reliable final accuracy gain. Report paired
validation scores, peer coverage, generated tokens, gradient norms, and wall
time, including negative results. No pilot automatically launches a full run.

Commit this plan to GitHub before launching these pilot experiments.
