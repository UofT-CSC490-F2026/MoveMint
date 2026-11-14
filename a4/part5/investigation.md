# Stopped SDPO run: degradation investigation

Run: `a4-d20-sdpo-original-openmath-ultrachat-s42-4gpu-r2`.
Stopped at the user's request on November 13, 2026. Last downloaded training
record: batch 81, 66 optimizer updates. The preserved step-60 checkpoint contains
47 updates and all four optimizer shards. The original SFT checkpoint is unchanged.

## What happened

The same 128 GSM8K questions were evaluated greedily with the same 256-token
budget before and after training. This is a collapse in reasoning behavior,
rather than an answer-parser failure:

| Measure | Starting SFT | SDPO batch 60 |
| --- | ---: | ---: |
| Correct answers | 40/128 (31.25%) | 2/128 (1.56%) |
| Average response length, whitespace-delimited words | 120.3 | 20.8 |
| Responses missing a parseable `####` numeric answer | 36 | 5 |
| Responses containing “problem is not correct” | 0 | 78 |
| Responses using the Python tool | 7 | 0 |

All 40 initially correct answers became incorrect; the two correct answers after
training were different questions. The model increasingly produced a generic
statement followed by a guessed answer: 0, 10, and 100 accounted for 64/128
responses. A typical output was “The problem is not correct, so the answer is
not correct,” followed by a boxed number and `####` answer.

Mean training correctness fell from 14.26% in batches 1–10 to 0.31% in batches
31–40. The fraction of question groups with a successful peer fell from 61.25%
to 4.38% over those windows. This left supervision concentrated on a few groups
and made some entire batches inactive. KL decreasing did not mean math improved.

## Main suspects and supporting evidence

**1. Aggressive auxiliary-parameter updates.** The trainer inherited nanochat's
RL optimizer settings without tuning them for dense distillation. In the exact
archived model implementation, the 0.05 initial multiplier still left
`x0_lambdas` at LR **0.025** and the smear/backout group at **0.01**. The CLI did
not expose those groups independently. The inference-only checkpoint comparison
measured these relative L2 changes after 47 updates:

| Parameter | Change relative to starting norm |
| --- | ---: |
| `smear_gate.weight` | 110.3% |
| `backout_lambda` | 47.8% |
| `smear_lambda` | 41.1% |
| `x0_lambdas` | 22.4% |
| Matrix groups, aggregated separately by shape | about 0.6–0.8% |

These parameters control information flow through the model. Their disproportionate
movement is an optimization warning, but the intervention below shows it is not
the sole explanation for collapse. It supports testing lower auxiliary rates,
not attributing the whole failure to those rates.
Muon and AdamW learning rates are not directly comparable to each other or to
the paper's AdamW rates.

We isolated this further with **inference-only parameter swaps** on the same
first 32 evaluation questions. No optimizer updates or checkpoint writes occurred:

| In-memory model | Correct |
| --- | ---: |
| Original SFT | 10/32 |
| Original SDPO batch 60 | 0/32 |
| SDPO batch 60, restoring SFT auxiliary parameters | 0/32 |
| Original SFT, substituting degraded auxiliary parameters | 7/32 |

The swapped set was `resid_lambdas`, `x0_lambdas`, `smear_gate.weight`,
`smear_lambda`, and `backout_lambda`. Damaged auxiliary parameters reduced
accuracy in this subset, but the trained remaining weights kept the model
collapsed even with healthy auxiliary parameters. Large gate movement is
therefore insufficient to explain the failure; the rest of the distillation
updates and their interactions matter. This 32-question intervention does not
measure a corrected model's full-test accuracy or prove which training setting
caused those harmful updates.

**2. A moving, unregularized teacher.** Student and teacher shared the current
weights. Once the student degraded, its teacher also changed. There was no EMA
teacher, initial-policy anchor, gradient clipping, or warmup. The implementation
used plain reverse KL. The SDPO paper explicitly reports benefits from teacher
regularization and divergence choices; its experimental configurations include
EMA and gradient clipping. This run was a simplified variant, not a reproduction
of that stabilized recipe. See [SDPO, Sections 2.3 and E.2](https://arxiv.org/html/2601.20802v2).

**3. Failure-only supervision and feedback dependence.** We distilled only
failed attempts, discarding successful trajectories from the loss. The paper's
teacher template also supplies successful attempts as their own correct
solutions. Our variant therefore had no direct distillation updates preserving
those successful trajectories. Shortest-peer selection and final-answer-only
verification also favor concise examples without certifying their reasoning.
The teacher can see the answer in its prompt, while the student must infer it.
Learning answer-only style without retaining the computation is consistent with
the observed outputs, though its causal contribution remains unisolated.

**4. Prompt wording is a plausible secondary factor.** Our teacher prompt warned
that the peer's reasoning might contain errors. An inference-only check compared
the current prompt with a simpler positive “Correct solution” prompt. Among the
first eight training questions, four had eligible successful peers. On those four:

| Original SFT model input | Correct |
| --- | ---: |
| Question alone | 2/4 |
| Question + peer, current prompt | 3/4 |
| Question + peer, simpler positive prompt | 4/4 |

The degraded model also obtained 3/4 with the answer-bearing peer context, but
mostly emitted the final answer without reasoning. One response repeated its
answer until the token limit. The original model can use feedback in some cases;
this is not evidence that nanochat is categorically too weak for SDPO. The probe
is small and selected for peer availability, and successful feedback-conditioned
generation does not establish reliable token-level credit assignment on failed
prefixes.

## Checks against implementation errors

- The loaded SFT step, tokenizer, questions, and generation settings matched.
- The first full batch reproduced the single-GPU reward, KL, and token counts.
- Numerical tests check the KL direction, teacher stop-gradient, and first/last
  response-token alignment.
- A real two-process CPU test checks global token normalization and an idle rank
  against a single global batch. The archived optimizer uses gradient averaging,
  matching the trainer's world-size compensation.
- The four-GPU smoke test checked replica parameter samples and all optimizer
  shards, including a batch with three idle ranks.
- The inherited generation API excludes terminal tokens. That leaves a gap in
  termination supervision and is worth repairing, especially given the repeated
  answer in the audit. Missing answer formatting decreased, so it does not
  explain the accuracy collapse by itself.

No loss-sign, alignment, or distributed-scaling error was found in these checks.
They do not exhaustively rule out every implementation issue.

The best-supported diagnosis is **reasoning/style collapse during unregularized
self-distillation**, with aggressive optimization, failure-only supervision,
and feedback-dependent shortcut learning as plausible contributors. The evidence
does not isolate their individual causal contributions. In particular, it does
not support the simpler claims that four-GPU scaling caused the failure, that
auxiliary gates alone caused it, or that nanochat cannot use peer solutions.

## Recommended next experiment

Keep this failed run as evidence. Start again from SFT, never the collapsed
checkpoint. First run short pilots with evaluations every 5–10 batches: lower
all learning rates and especially cap or freeze auxiliary gates; use a regularized
teacher and gradient clipping; test positive peer wording and include successful
trajectories in distillation. Vary components separately where practical to
identify which change matters. Stop pilots on a material validation drop rather
than waiting 60 batches. Use held-out training questions for choosing settings,
since the monitored GSM8K test sample must not become a tuning set.

Do not infer from this run that an external model is required. An external teacher
is a useful later comparison once optimization and supervision are stable.
No replacement training run was launched during this investigation. A short
single-H100 inference audit read the original and step-60 checkpoints without
performing optimizer updates. A second inference-only audit performed the
in-memory auxiliary-parameter swaps. Both audits have completed and all relevant
Modal apps are stopped with zero active containers.

## Reproducing the analysis

Downloaded artifacts are under
`a4/outputs/a4-d20-sdpo-original-openmath-ultrachat-s42-4gpu-r2/` (Git-ignored).
The inference audit is preserved in the Modal volume at
`nanochat_cache/a4/sdpo-diagnostics/peer-teacher-audit-v2/report.json` and locally
as `teacher_audit.json`.
The gate intervention is at
`nanochat_cache/a4/sdpo-diagnostics/aux-gate-intervention-v1/report.json`, and
locally at `gate_audit.json`.

Recompute the numerical summary with:

```powershell
a4/.venv/Scripts/python.exe -X utf8 a4/part5/analyze_sdpo.py a4/outputs/a4-d20-sdpo-original-openmath-ultrachat-s42-4gpu-r2
```
