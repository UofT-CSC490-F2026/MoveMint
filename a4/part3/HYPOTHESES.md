# HYPOTHESES.md — pre-registered predictions

Write each entry **before** the runs it predicts, then commit and push. For Part 5 this is graded:
the commit timestamp must predate the launch time recorded in `RUNS.md`. Never edit an entry after its
run starts. Add a dated "Outcome" line instead.

Template:
```
## H<part>.<n> — <short name>   (written YYYY-MM-DD, by <name>)
Claim:
Mechanism (with citation):
Prediction (metric, direction, magnitude, at which step, vs which baseline):
Falsified if:
Runs: <run names>
Outcome (filled after): <result, CI, supported / not supported>
```

## H3.0 — RL sharpens rather than expands (example, edit before committing)
ID note (2026-11-18, karkabbage): this entry was headed "H3.1" until 2026-11-18. It is renamed H3.0 because the
stop-token hypothesis below was registered as H3.1 (commits 74b84e8, 4333eac; RUNS.md; code comments). The
entry's text and outcome are unchanged.
Claim: GSM8K RL mainly raises pass@1 toward the SFT model's pass@8 ceiling.
Mechanism: with 0/1 rewards and mean-only advantage, only groups with ≥1 correct sample give gradient,
so RL reinforces answers the model can already produce (DAPO; Dr. GRPO; Karpathy's "pass@8 >> pass@1").
Prediction: in-training pass@1 rises by ≥2 points by step 467 while pass@8 rises by less in relative terms;
% zero-variance groups stays above 50%.
Falsified if: pass@8 rises as much as pass@1 in relative terms, or zero-variance groups < 30% throughout.
Runs: rl-baseline
Outcome (2026-11-13, a4-rl-baseline-r2, 400 eval problems × 8 samples, temp 1.0): pass@1 0.0125 → 0.140 at step 420
(+12.8 points, ×11), pass@8 0.1175 → 0.335 (×2.9), so pass@1 rose far more in relative terms. Zero-signal groups:
51% of all groups (49% all-wrong, 2% all-right). **Supported, with a caveat**: pass@8 also nearly tripled, which is
not pure sharpening. Most of the step 0 → 60 jump is format, not reasoning. The SFT model wrote `####` in only 42% of
eval samples, and 21% hit the 256-token limit. At step 60, 88% wrote `####`. So pass@8 at step 0 understates
what the SFT model could already solve (see H3.2 and FINDINGS.md §1).

## H3.2 — RL teaches the model to abort, because the stop token is never in the loss   (written 2026-11-13, post hoc)
Status: **post hoc**. Found in the baseline's logs, not pre-registered. Report it as an exploratory finding.
Observation: after step 60, eval samples that stop early without `####` (mid-sentence or right after a calculator
result, not truncated) rise from 11% to 17–38% (step 360: 38%). P(####) falls from 0.88 to 0.62–0.76, while
P(correct | ####) keeps rising from 0.11 to 0.20–0.23. In training rollouts, aborts concentrate after non-integer
calculator results: P(#### | some non-integer result) fell from 0.91 (early) to 0.52 (late); with all-integer
results it fell only from 0.82 to 0.73.
Mechanism (our hypothesis): `Engine.generate_batch` drops the sampled `<|assistant_end|>`/`<|bos|>`, and
`chat_rl.py` pads with mask 0, so the decision to stop never receives gradient. About 80% of samples are wrong.
Their tokens get negative advantage, which lowers the probability of the sampled continuation and raises every
other token, including the never-penalised stop tokens. This is most likely in contexts that are usually wrong,
such as after a non-integer intermediate. Under 0/1 reward, an aborted wrong answer and a completed wrong answer
earn the same reward, so nothing pushes back. Related: Ren & Sutherland, "Learning Dynamics of LLM
Finetuning", ICLR 2025, arXiv:2407.10490. They show negative gradients reshape probability mass in non-obvious ways (the
"squeezing effect"). Our stop-token story is a related claim, not one they make.
Test (optional run, needs a code flag): include the terminal token in the loss for non-truncated samples.
Predicted: the abort rate stays near its step-60 level (≤ 12%). Indirect test: H4.1.

## Part 4 analysis plan (applies to H4.1–H4.3; written 2026-11-13, before any Part 4 run)
- Comparisons: each run vs `a4-rl-baseline-r2` at step 240, on the same 400 eval problems.
- Primary metric: per-problem accuracy over 8 samples, paired bootstrap over problems (SE ≈ 0.7 points, MDE ≈ 2 points;
  FINDINGS.md §7). The logged pass@1 (SE ≈ 1.7) is reported but not used for decisions.
- Secondary: greedy full-test accuracy, paired if per-problem output is available.
- One seed per run, so seed variance is unmeasured. Differences inside the CI are "not distinguishable".
Amendment (2026-11-14, before any Part 4 run; the text above and H4.1-H4.3 are unchanged):
- Part 4 runs go the **full 467 steps** (no `--stop-step`), the same configuration as the Part 3 baseline, as the
  handout asks ("same configuration as the original RL script"). They run on 4xH100 like `a4-rl-baseline-r2`, from the
  same SFT step 467, at the same commit, on dan's and Karyna's own Modal accounts (same image, weights and flags).
- Matched step for every comparison: **step 420** (last in-training eval) instead of 240, plus the final greedy
  full-test eval (1,319 problems) of the step-466 checkpoint. Step-240 numbers are still reported as a mid-run check.
- Baseline values at step 420 (`a4-rl-baseline-r2`, 400 eval problems x 8 samples): 8-sample accuracy **0.152**,
  P(####) **0.762**, P(correct | ####) **0.200**, accuracy on the 265 eval problems with >= 3 reference steps **0.095**.
  Greedy full test: **15.01%** (198/1319). (At step 240: 0.138, 0.743, 0.186, 0.081.)
- Every threshold in H4.1-H4.3 that names step 240 or a step-240 baseline value applies at step 420 against these
  values, with the same margins (e.g. H4.1: 8-sample accuracy >= 0.152 + 2 points; H4.2: P(correct | ####) >= 0.200 +
  2 points). H4.1's P(####) >= 0.85 applies at every eval from step 60 to 420.
- The baseline step-240 eval-only run is no longer needed: the step-466 greedy eval is already in `eval_rl.log`.
- Note (2026-11-14, karkabbage, before any Part 4 run): "dan" above is Erin (erinkim16).
- Greedy comparison, made paired (2026-11-14, before any Part 4 run): `chat_eval --save-outputs` now writes per-problem
  results, and `modal_rl.py` passes it for every final eval. The baseline's step-466 checkpoint is re-evaluated once
  with `--eval-only rl --run a4-rl-baseline-r2 --eval-step 466` to get its per-problem results. Each Part 4 run's
  greedy accuracy is then compared with the baseline's by a paired bootstrap over the 1,319 problems (McNemar as a
  check). If the re-evaluated baseline total differs from 198/1319, report both and use the re-evaluated one for pairing.

## H4.1 — Format reward stops the abort drift and recovers the lost pass@1   (written 2026-11-13, by karkabbage)
Reward: `--reward format` = correct + 0.1 × [last line has a parseable `#### <number>`] (`gsm8k_rewards.reward_format`).
Claim: a small bonus for finishing with an answer line keeps P(####) high. Correctness given `####` keeps
improving as in the baseline, so pass@1 = P(####) × P(correct | ####) is higher at a matched step.
Mechanism:
- Aborted samples now earn less than completed wrong ones, so they get a negative advantage relative to their
  completed siblings (they are no longer neutral, H3.2).
- Gradient returns to 86% of the all-wrong groups. Re-scoring the baseline's rollouts, zero-signal groups fall from
  51% to 9% (FINDINGS.md §4). DAPO (Yu et al. 2025) handles zero-variance groups by filtering prompts out
  ("dynamic sampling"). We instead add variance with a secondary, verifiable signal.
- Rule-based format rewards next to an accuracy reward are standard: DeepSeek-R1 (DeepSeek-AI 2025) used
  accuracy + format rewards, and avoided neural reward models because of reward hacking.
- Format rewards are known to saturate quickly, so the effect should show by the step-60 eval.
Prediction (vs `a4-rl-baseline-r2`, both at step 240, same SFT step 467, same seed):
- in-training eval P(####) ≥ 0.85 at every eval from step 60 to 240 (baseline: 0.88, 0.83, 0.69, 0.74);
- in-training accuracy (8-sample paired metric) at step 240 ≥ baseline + 2 points (baseline 0.145; P(####) 0.74 → 0.88 at a fixed
  P(correct | ####) = 0.186 gives +2.6);
- greedy full-test accuracy: higher, but probably within the ~2-point minimum detectable effect. Report the paired
  difference and its CI;
- frac_zero_signal_groups (W&B) ≤ 0.15 throughout.
Hacking risk (Ng et al. 1999: shaping that is not potential-based can change the optimal policy): guessing
`#### <n>` early earns the bonus cheaply. Signature: mean tokens < 40 or tool calls per sample down by > 50%,
with P(correct | ####) flat or falling. Show 2–3 such outputs if seen.
Falsified if P(####) at steps 180 and 240 is not ≥ 5 points above the baseline's, or if pass@1 at step 240 is
below the baseline's.
Runs: a4-rl-format (vs a4-rl-baseline-r2 @240)
Amendment (2026-11-13, before any Part 4 run; the text above is unchanged):
- Correction: the baseline's 8-sample accuracy at step 240 is **0.138** (= 0.743 × 0.186). The "0.145" above is the
  logged 1-sample pass@1. The +2-point threshold applies to the 8-sample metric, against 0.138.
- The +2.6 estimate assumes P(correct | ####) stays fixed. Part 3 found the opposite: aborts happen where the model is
  usually wrong (after a non-integer result, answers are right 5–6% of the time). If the recovered answers are right
  5–15% of the time, 14 points of P(####) are worth only +0.7 to +2.1 points, at or below the 2-point minimum
  detectable effect. We keep the prediction, but a "not distinguishable" result on accuracy is likely, and then the
  P(####) prediction is the test of the mechanism.
- Expect P(correct | ####) to *fall* under this reward even if nothing gets worse, because fewer wrong answers are
  hidden by aborts. Do not read that fall as worse reasoning.
- "pass@1" in "Falsified if" means the 8-sample accuracy, tested with the paired bootstrap.

Outcome (2026-11-14, a4-rl-format vs a4-rl-baseline-r2, 400 eval problems x 8 samples, paired bootstrap over
problems, 95% CI; `figures/part4/compare_runs.md`): **mechanism supported, accuracy gain not distinguishable; not falsified.**
- P(####) at steps 60-420: 0.880, 0.936, 0.848, 0.900, 0.859, 0.847, 0.844 (baseline 0.883, 0.828, 0.688, 0.743,
  0.745, 0.616, 0.762). The ">= 0.85 at every eval" prediction is missed by under 1 point at steps 180, 360 and 420.
  Paired difference: +15.6 [+13.2, +18.2] at step 240, +8.1 [+5.5, +10.8] at step 420, so the falsification
  condition (not >= 5 points above the baseline) is not met.
- 8-sample accuracy at step 420: 0.169 vs 0.152, +1.7 [-0.2, +3.6]. Below the +2-point prediction and inside the CI:
  not distinguishable (at step 240: +0.5 [-1.5, +2.6]). It is not below the baseline, so not falsified.
- P(correct | ####) at step 420: 0.200 vs 0.200 (lower than the baseline at steps 180-360, as the amendment expected).
- Greedy full test: 16.91% (223/1319) vs 15.01% (198/1319). Paired (baseline step 466 re-evaluated 2026-11-17 on
  alessiacodes, 198/1319 again): +1.9 [+0.2, +3.7], 84 only format right vs 59 only baseline right, McNemar exact
  p = 0.044. The only Part 4 difference whose CI excludes 0, but one of six greedy comparisons in compare_runs.md;
  with a Bonferroni correction (p < 0.0083) it is not significant. Secondary metric, so it does not change the verdict.
- Zero-signal groups: 11% in steps 0-59, then about 18% (baseline 45-54%). The "<= 0.15 throughout" prediction is
  missed; the re-scored estimate of 9% was too low.
- Hacking signature not seen: mean tokens 82 (baseline 77), calculator calls 2.59 per sample (baseline 2.33).
- Aborts after a non-integer calculator result (H3.2): P(####) given such a result is 0.84 late in training, against
  0.52 in the baseline.

## H4.2 — Process (intermediate-value) reward improves reasoning on hard problems   (written 2026-11-13, by karkabbage)
Reward: `--reward process` = correct + 0.2 × F1(model's calculator results, reference `<<expr=result>>` results).
A correct answer always gets the full 0.2, so a correct answer by another route is never paid less.
Claim: partial credit for correct intermediate values improves P(correct | ####), mostly on problems with
≥ 3 reference steps, where the baseline gets < 20% and has almost no mixed groups.
Mechanism:
- 49% of groups are all-wrong (zero gradient). Process F1 gives signal in 81% of them.
- Among wrong samples, F1 tracks how solvable the problem is: the correlation between a problem's mean wrong-sample F1
  and its solve rate is r = 0.26. So the signal mostly points the right way.
- The largest error class is "wrong setup", 42% of wrong samples: the calculator is right but the expression is wrong.
  Step-level credit targets exactly that.
- Literature: outcome vs process feedback on GSM8K (Uesato et al. 2022) and process supervision (Lightman et al. 2023)
  find step-level signal reduces reasoning errors. GSM8K's `<<…>>` calculator annotations (Cobbe et al. 2021) give
  us free, rule-based step labels with no learned reward model. DeepSeekMath (Shao et al. 2024, arXiv:2402.03300) runs GRPO with
  process supervision.
Prediction (vs baseline @240):
- P(correct | ####) at step 240 ≥ baseline + 2 points (baseline 0.186);
- "wrong setup" + "stopped at an intermediate step" share of wrong samples (late phase) down by ≥ 5 points
  (baseline late: 0.396 + 0.084);
- rollout accuracy on problems with ref_steps ≥ 4 higher than the baseline over the same steps.
Risks:
- It rewards the reference's route. Valid alternative routes get no partial credit when wrong.
- Hacking: compute plausible intermediates, then stop without `####`. The process credit does not need an answer
  line, so the abort rate may *rise*. Watch frac_no_answer.
- Calculator spam is limited by F1's precision term (unit test `test_process_resists_calculator_spam`).
Falsified if P(correct | ####) at step 240 is not above the baseline's, or if the setup/intermediate error shares do not fall.
Runs: a4-rl-process
Amendment (2026-11-13, before any Part 4 run; the text above is unchanged):
- P(correct | ####) can rise through selection alone: if this reward increases aborts (the hacking risk above), the
  remaining answers are the easier ones. So the **primary test is the 8-sample accuracy over all samples** at step 240
  (baseline 0.138), with the same accuracy on eval problems with ≥ 3 reference steps as the targeted check.
  P(correct | ####) is reported next to P(####) and counts as support only if P(####) does not fall below the baseline's.
- "Stopped at an intermediate step" samples earn high F1 by construction (their calculator results match the
  reference's), so this reward may not reduce that category. The ≥ 5-point prediction stands for the two shares together.

Outcome (2026-11-14, a4-rl-process vs a4-rl-baseline-r2, same method as the H4.1 outcome): **falsified.**
- Primary test, 8-sample accuracy at step 420: 0.157 vs 0.152, +0.5 [-1.3, +2.4], not distinguishable
  (step 240: +0.8 [-1.2, +2.9]).
- Problems with >= 3 reference steps (265): 0.091 vs 0.095, -0.5 [-2.4, +1.4], not distinguishable.
- P(correct | ####) at step 420: 0.210 vs 0.200, +1.0, below the +2-point prediction. P(####) 0.748 vs 0.762
  (-1.4 [-4.1, +1.2]), so no selection effect to discount.
- "Wrong setup" + "stopped at an intermediate step", late phase: 0.407 + 0.105 = 0.512 vs the baseline's
  0.396 + 0.084 = 0.480. The share rose by 3 points instead of falling by 5, which meets the falsification condition.
  (Shares are of wrong samples, so part of the rise is the smaller abort share: 0.31 vs 0.37.)
- Greedy full test: 15.01% (198/1319), the same total as the baseline. Paired: +0.0 [-2.0, +1.9], 84 problems each
  way, McNemar p = 1.0, so the totals match but the runs solve different problems.
- Hacking risk (stop without `####`): not seen as a rise. Late-phase abort share is 0.31 against the baseline's 0.37,
  and P(####) drifts down as in the baseline (0.877 at step 60 to 0.748 at step 420).
- Zero-signal groups fell as predicted (6-14% vs 45-54%), so the extra gradient did not turn into accuracy.
- Process vs format, 8-sample accuracy at step 420: -1.2 [-3.2, +0.9]; greedy -1.9 [-3.9, +0.0] (paired, McNemar
  exact p = 0.063). Not distinguishable.
Outcome addendum (2026-11-18, karkabbage; the prediction and outcome above are unchanged):
- The verdict holds on the pre-registered measure (share of wrong samples, late phase). On shares of *all* eval samples
  at step 420, wrong setup + stopped at an intermediate step fall 2.4 points (0.449 vs 0.473), less than the predicted 5,
  with neither class's CI excluding 0: "not supported" on that measure, not "falsified".
- The third prediction (rollout accuracy on problems with ref_steps >= 4, same steps) was not reported before. Paired by
  training problem over all steps: +1.7 [+1.2, +2.2] points (0.088 vs 0.071), so it holds nominally. But format gains
  +1.5 [+1.0, +2.1] on the same problems, and the 8-GPU rerun of the baseline is +1.5 [+0.8, +2.2] above r2 through
  step 252, so the gain is within run-to-run variation (`figures/part4/compare_errors.md`).

## Hardware note (2026-11-18, karkabbage; applies to the Part 4 analysis plan and H4.1-H4.3)
The 2026-11-14 amendment says the Part 4 runs use 4xH100. W&B system metadata shows a4-rl-format and a4-rl-process ran on
4x NVIDIA H200 (Modal may serve a `gpu="H100"` request on an H200; `"H100!"` opts out). a4-rl-stoptoken ran on H100.
The GPU type of a4-rl-baseline-r2 and a4-rl-combined is still to be confirmed in W&B. Step-0 eval samples: format and
process identical to each other (3200/3200), 563/3200 identical to r2; combined 762 to r2 and 2217 to format/process;
stoptoken 2209 to r2. No prediction or verdict changes; the run-to-run threshold came from two runs in the same
workspace, so it may understate the variation between these runs.
Update (2026-11-19, karkabbage): W&B metadata confirms a4-rl-baseline-r2 ran on 4x H100 80GB HBM3 and a4-rl-combined
on 4x H200, so all three reward runs ran on H200 and the baseline on H100. Same GPU type does not guarantee identical
samples across workspaces (combined vs format/process: 2217/3200; stoptoken vs r2, both H100: 2209/3200).

## H4.3 — Combined reward is at least as good as the best single reward   (written 2026-11-13, by karkabbage)
Reward: `--reward combined` = correct + format (0.1) + process (0.2). The best wrong answer earns 0.3 < 1.
Claim: format fixes P(####) (H4.1) and process improves P(correct | ####) (H4.2). They act on different factors of
pass@1, so the effects should roughly add. Format also blocks process's stop-without-answer hack.
Zero-signal groups in the re-scored baseline rollouts: 4% (vs 51%).
Prediction: pass@1 at step 240 ≥ the better of a4-rl-format / a4-rl-process; P(####) as in H4.1;
P(correct | ####) as in H4.2.
Caveat: with r − mean advantages and no std normalisation, a larger reward spread scales the update, like a higher LR
(mean |advantage| 0.144 → 0.188 on the re-scored rollouts). A gain could partly be an effective-LR effect.
Note it; there is no budget for an LR-matched control.
Falsified if combined is more than 1 SE below the best single reward on in-training pass@1 at step 240.
Runs: a4-rl-combined
Amendment (2026-11-13, before any Part 4 run; the text above is unchanged):
- Metric: "pass@1" here means the 8-sample accuracy, as in the analysis plan. Falsified if combined is below the best
  single reward and the 95% paired-bootstrap CI of the difference excludes 0 (this replaces "more than 1 SE on
  in-training pass@1"). A difference inside the CI is "not distinguishable", which neither supports nor falsifies H4.3.
- The numbers quoted in H4.1–H4.3 (zero-signal 9% / 12% / 4%, 81% of all-wrong groups, mean |advantage| 0.188) come
  from `REWARDS` in `gsm8k_rewards.py` at commit b20b8b9 (`format`, `process`, `combined`). `figures/summary.md` was
  regenerated from that code on 2026-11-13. If the reward code changes before launch, re-run `analyze_rl.py` and
  add a dated note here with the new numbers.
- 2026-11-14, before any Part 4 run: fixed number matching in `process` (`_canon` rounded to 6 significant digits, so
  e.g. 2500000 matched 2500000.5). Re-scoring all 119,552 baseline rollouts changes 0 rewards, so every number quoted
  in H4.1–H4.3 is unchanged.

Outcome (2026-11-14, a4-rl-combined vs a4-rl-baseline-r2, same method as the H4.1 outcome): **not distinguishable
from the best single reward; not falsified, not supported.**
- 8-sample accuracy at step 420: 0.164 vs baseline 0.152, +1.2 [-0.8, +3.2] (step 240: +1.7 [-0.3, +3.8]). Against
  the best single reward (format, 0.169), paired: combined - format -0.4 [-2.7, +1.8] at step 420 (+1.2 [-1.0, +3.4]
  at step 240). The CI includes 0, so the falsification condition is not met.
- P(####) at steps 60-420: 0.797, 0.886, 0.788, 0.844, 0.828, 0.879, 0.816; paired vs baseline +10.1 [+7.4, +12.8]
  at step 240 and +5.3 [+2.6, +8.1] at step 420. H4.1's ">= 0.85 at every eval" is missed at 5 of 7 evals, and the
  gain at 420 is smaller than format alone (+8.1).
- P(correct | ####) at step 420: 0.201 vs 0.200, below H4.2's +2 points, as in the process run.
- Problems with >= 3 reference steps: 0.103 vs 0.095, +0.8 [-1.4, +3.0], not distinguishable.
- Greedy full test: 16.22% (214/1319). Paired vs format: -0.7 [-2.6, +1.3] (91 only format right, 82 only combined
  right, McNemar p = 0.54); vs process +1.2 [-0.8, +3.3] (p = 0.28). Vs the baseline: +1.2 [-0.8, +3.2], 99 only
  combined right vs 83 only baseline right, McNemar p = 0.27.
- Zero-signal groups: 1% in steps 0-59, rising to 8% late (baseline 45-54%). Mean |advantage| 0.190 vs the
  baseline's 0.144, as predicted (0.188), so the effective-LR caveat applies to any gain.
- Wrong samples earn 0.08 format and 0.057 process on average; 58% of wrong samples get some process credit.
- Hacking signature not seen: late-phase mean tokens 79.5 (baseline 76.6), calculator calls 2.50 (baseline 2.32).

## H3.1 — Training the stop token prevents the abort drift   (written 2026-11-18, by karkabbage)
Background (Part 3, Section 3.3): under upstream's 0/1 reward, the baseline increasingly *aborts* (stops without an
answer line before the 256-token limit). Eval abort share in a4-rl-baseline-r2: 0.115 at step 60, 0.311 at 180,
0.257 at 240, 0.254 at 300, 0.384 at 360. Post hoc explanation: `Engine.generate_batch` drops the sampled terminal
token and `chat_rl.py` masks padding, so the decision to stop never receives a gradient; negative advantages on wrong
samples push down the sampled tokens and indirectly raise the never-trained end token.

Change: `--train-stop-token` (default off = upstream). After rewards are computed, the sampled terminal token
(`<|assistant_end|>`, or `<|bos|>` if that is what was sampled) is appended with mask 1, so its log-probability is
weighted by the sample's advantage like any other sampled token. Truncated samples are unchanged. Reward (`correct`),
seeds, problem order, SFT step 467, 4xH100, LR schedule and every other setting match a4-rl-baseline-r2. Code:
`nanochat/stop_token.py`, `scripts/chat_rl.py`, `nanochat/engine.py` (`return_terminals`, sampling unchanged);
tests in `tests/test_stop_token.py`.
Not strictly one variable: each stopped sample gains one valid token, so the loss's token-count normaliser grows by
about 1 per ~78 tokens and every other token's weight shrinks by roughly 1%. We expect this to be negligible next to
the new gradient on the stop token, but it is a second, small change.

Claim: if aborts grow because stopping is never penalized, training the stop token prevents most of the drift.
Mechanism prediction (logged per step to W&B): `p_stop_at_abort`, the probability of the stop token where the model
stopped without an answer line, falls over training, while `p_stop_after_answer` stays high. (Not logged for the
baseline, so this is a within-run trend, not a comparison.)

Run: `a4-rl-stoptoken`, `--stop-step 300` (evals at 60, 120, 180, 240, 300; same LR schedule as the full run).
Comparison: a4-rl-baseline-r2 at the same steps (no new baseline run is needed).

Primary metric: eval abort share (no answer line, not truncated; 400 problems x 8 samples), paired by problem against
a4-rl-baseline-r2 with a paired bootstrap (95% CI).
Pre-launch noise check (`noise_check.py`, a4-rl-baseline vs a4-rl-baseline-r2 at steps 60-240): two runs with
identical settings differ only in floating-point order, so their abort gap is run-to-run noise that the bootstrap over
problems does not capture. Threshold T = max(5, 2 x the largest gap at steps 60-240), rounded up to a whole point,
fixed in a dated amendment below before launch. If the noise check cannot be done, T = 10.
Prediction: abort share at least T points below the baseline's at steps 180, 240 and 300, each with a CI excluding 0.
Falsified if the abort share is not distinguishably lower (CI includes 0) at two or more of steps 180, 240 and 300.
A reduction that is distinguishable but smaller than T supports only a weaker claim: the stop token contributes to
the drift but is not its main cause.
Secondary (not part of the verdict): 8-sample accuracy not distinguishable from the baseline (Part 4 showed that
recovered answers are mostly wrong); most of the reduction in mid-sentence and at-calculator aborts.
Risks to monitor: pushing the stop token down after wrong *completed* answers may teach the model to keep writing after
`#### n`. Report mean length, truncation rate and text after the answer line; truncation above 2% is itself a failure.
Seed variance: one run, as in Parts 3-4; the noise check gives a rough size for it.
Amendment (2026-11-18, after the noise check, before any H3.1 run; the text above is unchanged):
- Noise check (`figures/noise_check.md`): eval abort share, a4-rl-baseline-r2 minus a4-rl-baseline (identical
  settings, 4 vs 8 GPUs): +0.2 [-1.5, +1.9] at step 60, -3.9 [-6.4, -1.5] at 120, +3.7 [+1.0, +6.4] at 180,
  +7.0 [+4.3, +9.8] at 240. Step 0 samples are identical. Largest gap 7.0 points, so T = max(5, 2 x 7.0) = 14 points.
- The gaps at 120-240 exclude 0, so a CI that excludes 0 does not by itself separate an effect from run-to-run noise.
  Verdict rules, replacing the ones above:
  - Supported: abort share at least 14 points below a4-rl-baseline-r2 at each of steps 180, 240 and 300, and below
    a4-rl-baseline (the 8-GPU run, evals to step 240) at steps 180 and 240 with CIs excluding 0. Requiring both baselines
    guards against r2 being an unusually abort-prone run (it is 7 points above the 8-GPU run at step 240).
  - Inconclusive: lower than r2 but by less than 14 points at one or more of those steps (within twice the observed
    run-to-run gap).
  - Falsified: abort share not lower than r2 (difference >= 0, or CI includes 0) at two or more of steps 180, 240, 300.
- Expected size if the mechanism is right: aborts stay near the step-60 level (about 11%) instead of rising to 25-31%,
  a 14-20 point reduction; the format reward reduced the answer-line gap by 15.6 points at step 240.

Outcome (2026-11-18, a4-rl-stoptoken vs a4-rl-baseline-r2 and a4-rl-baseline; `figures/h31_compare.md`,
`h31_compare.py`): **inconclusive under the pre-registered rule. The predicted effect appears from step 60 to 240 and
then reverses.**
- Eval abort share, run minus r2 (paired bootstrap, 95% CI): -10.2 [-11.9, -8.6] at step 60, -15.7 [-17.7, -13.8] at
  120, -30.1 [-32.8, -27.5] at 180, -21.2 [-23.8, -18.8] at 240, **+22.2 [+19.3, +25.2] at 300** (0.477 vs 0.254).
  Against the 8-GPU baseline: -26.4 [-28.9, -24.0] at 180 and -14.2 [-16.3, -12.2] at 240.
  Supported needs >= 14 points below r2 at 180, 240 and 300: met at 180 and 240, failed at 300. Falsified needs "not
  lower" at >= 2 of the three steps: only step 300. So inconclusive.
- Mechanism (W&B `p_stop_at_abort`, 20-step means): the probability of the stop token where the model aborted falls
  from 0.65 (steps 0-19) to 0.26 (40-59), 0.08 (200-219) and 0.005 (300), as predicted. `p_stop_after_answer`
  stays 0.99-1.00 until step 240, then falls to 0.94.
- Late collapse (training rollouts, 20-step windows): aborts 1-2% from step 40 to 239, then 7.3% (240-259), 22.6%
  (260-279), 39.4% (280-299); "stopped inside a calculator call" 0.2% -> 14.6%; training accuracy 0.25 -> 0.14.
  Post hoc reading, not tested: by then the stop token has low probability (~1%) at many positions instead of high
  probability at a few, so over ~90 tokens a sample still stops somewhere by chance; and the end of an answer becomes
  less certain too (0.94). Pushing the stop token down where the model aborts does not by itself teach it where to stop.
- Truncation (secondary risk): 0.3% at step 60, 3.0% at 120, 2.2-2.4% from 180 to 300 (baseline ~0%), above the 2% flag.
  The truncated samples repeat the digits of a non-integer calculator result (e.g. 6.666...) until the token limit.
- Accuracy: 8-sample accuracy not distinguishable from r2 at steps 60-240 (-0.7 to +1.2 points); -4.3 [-6.3, -2.4]
  at step 300. Greedy, full test set, step 300: 13.12% (173/1319); r2's final checkpoint (step 466) is 15.01%.
- Step-0 eval samples differ from r2's (pass@8 0.110 vs 0.118), as they did for every Part 4 run; the noise check
  that set T used two runs whose step-0 samples were identical.

## H5.1 — (Part 5, to write before launch)
