# Verified D32 guidance with and without a frozen D20 anchor

## Motivation and hypothesis

Same-model SDPO did not improve full GSM8K test accuracy. Combined-data D20
SFT scored 366/1319 (27.75%); SDPO batch 20 scored 365/1319 (27.67%) and
batch 200 scored 260/1319 (19.71%). Original SFT also deteriorated, from
30/1319 to 3/1319. We therefore test whether a separate frozen larger model
provides complementary information, without assuming that size implies
better GSM8K performance. Both variants start fresh from **combined-data D20
SFT checkpoint 1123**, never from the degraded SDPO weights.

The official downloadable teacher is **SFT D32 step 650**, not a raw
pretraining checkpoint: `karpathy/nanochat-d32`, pinned Hugging Face revision
`016dba034c9c0ca9033ad1bc721bceff54680600`. It has 32 layers and a 65536-token
vocabulary. Our student uses 32768 tokens. We restore the historical teacher
architecture from nanochat commit `5fd0b13`, record its source hash, strictly
load every weight, and freeze the teacher. No D32 pretraining is required.

Prediction: verified external guidance alone may still reduce accuracy;
adding the frozen starting-D20 anchor will reduce degradation and may produce
a modest **0--2 percentage-point gain** over combined SFT on full GSM8K.
These are hypotheses, not results. The teacher's reported SFT GSM8K score
(12.74%, a different evaluation protocol) is below our combined D20 score;
we are testing complementary knowledge, not assuming a superior teacher.

## Controlled pair and objective

For each training question, D32 generates one greedy attempt (256-token cap).
Its final answer is checked with the existing GSM8K verifier. Only questions
where D32 passes receive external distillation guidance. Its answer is used
only for this gate: neither that solution nor the gold solution is inserted
into either model's scoring prompt. Correct final answers do not guarantee
correct intermediate reasoning. Raw teacher confidence is not a gate.

The current student generates all 16 training attempts per question, even
when the teacher fails. Both models score those student trajectories with
their own tokenizer. This is on-policy distillation, not SFT on D32 solutions.
The external teacher remains fixed throughout; no reward policy gradient is
added. The losses are

`L = 0.1 * L_external + beta * KL(student || frozen starting D20)`

where **beta=0** for `guidance`, and **beta=1** for `anchored`. External loss
is averaged over eligible aligned positions. Anchor loss is averaged over
all generated student positions, including questions the teacher failed.
Both mask prompt and calculator-forced tokens. The anchor is a separate
frozen copy of SFT 1123, not EMA and not the previous iteration's student.

### Explicit cross-tokenizer approximation

This implementation adapts the shared-prefix/teacher-feedback principle in
GKD and Thinking Machines OPD; it is **not an exact reproduction of GOLD**.
Following GOLD's emphasis on textual alignment and semantic vocabulary
matches, we align positions only where both tokenizations have consumed
identical response bytes. We compare probabilities of identical token byte
strings (special tokens match by their semantic names), placing all remaining
probability mass into one `OTHER` category. Reverse KL is computed between
these normalized coarsened distributions. Unmatched mass is retained rather
than renormalizing only the intersection. Unaligned prefix positions are
skipped, not matched by numeric ID or ranked probability. Invalid UTF-8,
changed round trips, context overflow, and trajectories with less than 50%
prefix alignment are rejected and logged. The first response position is
always a shared prefix when there are valid generated tokens.

This is approximate cross-tokenizer next-token distillation, **not exact
full-vocabulary or full-text KL**: `OTHER` contains different strings in each
vocabulary and the loss omits unaligned positions. We report shared vocabulary,
gating rate, aligned positions, eligible-position coverage, and rejections.
The same approximation is used for both variants, so the pair isolates the
anchor weight. Comparisons to earlier SDPO also change the feedback source,
eligibility and loss alignment, and cannot isolate teacher size alone.

## Pilot budget and checkpoint selection

- Two short pilots, **20 batches each**, two H100s per pilot; global batch
  remains 16 questions, 16 samples/question, seed 42, T=1, no top-k, 256 tokens.
- Keep the successful-attempts pilot's conservative optimizer: LR fraction
  .005, auxiliary LR multiplier .1, gradient norm cap 1, linear horizon 467.
- Hold out the last **256** seed-42-shuffled GSM8K training questions from
  every rollout; these may have appeared in SFT. This is larger than the
  earlier 64-question validation set, so validation scores are not directly
  comparable across those experiments. Evaluate initially and every 5 batches.
- Evaluate frozen D32 initially on the same 256 questions with the same
  decoder/verifier; preserve per-question responses for paired error analysis.
- Stop after **two consecutive evaluations** at least **4/256** correct
  answers below the starting student (1.5625 percentage points).
- Save checkpoint zero and every 5 batches. Select the highest validation
  accuracy, breaking ties in favor of the earlier checkpoint, including SFT.
  Report selected and final checkpoints separately; no full epoch is promoted
  automatically. Full GSM8K test evaluation follows checkpoint selection.
- Run a two-batch technical smoke test with both teacher and anchor losses,
  require at least one actual externally supervised update, verify student
  replicas, and verify teacher/anchor received no gradients and were unchanged.
- Log both variants to W&B and persist configurations, teacher/source hashes,
  gate responses, validation responses, scalar metrics and optimizer shards.

Commit this plan to GitHub before launching training. The normal runner is
smoke-only unless `--no-smoke-only` is explicitly supplied.

## Literature and checkpoint sources

1. Agarwal et al. (ICLR 2024), *On-Policy Distillation of Language Models:
   Learning from Self-Generated Mistakes*. https://arxiv.org/abs/2306.13649
   Student-generated trajectories with teacher distribution feedback.
2. Lu et al., Thinking Machines Lab (2025), *On-Policy Distillation*.
   https://thinkingmachines.ai/blog/on-policy-distillation/
   Frozen-teacher reverse KL along student trajectories. Their sampled-token
   policy-gradient implementation differs from our direct coarsened-KL loss.
3. Hugging Face TRL, *General Online Logit Distillation (GOLD) Trainer*.
   https://huggingface.co/docs/trl/main/en/gold_trainer
   Motivation for cross-tokenizer text/span alignment and shared-token
   matching. Our simpler coarsening is explicitly described above; it does not
   implement GOLD's span merging or unmatched-token sorted ULD objective.
4. Official weights: https://huggingface.co/karpathy/nanochat-d32
   Metadata: https://huggingface.co/karpathy/nanochat-d32/blob/main/meta_000650.json
   Published training/evaluation: https://github.com/karpathy/nanochat/discussions/8

The verified-question gate and frozen-starting-student anchor are our proposed
experimental controls, not claims that these sources guarantee no forgetting.
