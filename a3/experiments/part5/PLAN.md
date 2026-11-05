# Part 5 proposal

Prepared November 5, 2026. Budget target: US$50 for training and evaluation.
This is the earlier proposed experiment design. The user's later instruction
selects the supplied guide through step 4; see [EXECUTION.md](EXECUTION.md) for
the active configuration and execution record, including QK normalization on.

## Recommended configuration

| Choice | Proposal | Reason |
|---|---|---|
| Final model | d16, width 1024, 8 query/KV heads, head dimension 128 | A meaningful increase over Part 2 d12 with room for controls in the budget |
| Architecture | Peri-LN; `rope_pattern=RRRN`; `window_pattern=SSSL`; QK normalization disabled | Combine the two implemented architecture changes, subject to the Part 2 results and a combination pilot |
| Context | 2048 throughout | Hold context fixed for the size comparison; Part 4 separately studies context extension |
| Tokenizer | Existing Part 2 32,768-token BPE, verified and frozen by hash | Keep pico and nano tokenization identical; do not use Part 4's 4096-token tokenizer |
| Corpus | ClimbMix-400B shuffle, same source as Part 2 | Preserve the training distribution while increasing model and token budget |
| Training horizon | Upstream ratio 12 times transformer-matrix plus output-head parameters | Preserve the Part 2 training recipe; this is an engineering choice, not a claimed universal optimum |
| Hardware | One Modal H100 80GB, compiled training, Flash Attention 3, FP8 matmuls | Matches the existing Part 2 path and supports sliding-window kernels |
| Optimizer | Existing Muon/AdamW recipe and automatic depth scaling | Avoid adding an optimizer experiment to the architectural comparison |
| Tracking | W&B plus source snapshot, resolved config, data/tokenizer hashes, checkpoint metadata | Make the final comparisons reproducible |

The combined preset is `peri-ln-rnope-swa`. Explicitly retain `SSSL` for
attention: the preset alone does not set window sizes. At context 2048, the
current implementation gives short layers a left window of 512; confirm the
resolved configuration rather than relying on stale comments in the CLI.

Parameter/token estimates below are calculated from the current tensor shapes
with Peri-LN enabled, vocabulary 32768, and full query/KV head counts. Verify
with model metadata during preflight. The approximate FLOPs column uses 6ND
with N = scaling parameters; it omits attention overhead and is not measured
runtime.

| Depth | Total parameters | Scaling parameters | Target tokens | Approx. training FLOPs |
|---|---:|---:|---:|---:|
| d8 | 125.84M | 41.94M | 0.503B | 0.127e18 |
| d12 (Part 2 pico) | 286.28M | 110.10M | 1.321B | 0.873e18 |
| d16 (recommended nano) | 536.90M | 234.88M | 2.819B | 3.972e18 |
| d20 (stretch alternative) | 896.58M | 435.16M | 5.222B | 13.634e18 |

Report total and scaling parameter counts separately. Value embeddings make
them substantially different in this nanochat revision. Steps round the target
token count to the actual batch size.

## Dataset scope: unresolved assignment wording

The handout says "full pre-training dataset" without defining a subset. The
instructor has not clarified this. The linked repository uses ClimbMix-400B;
its published repository is about 600GB. A 2.819B-token run is a corpus subset,
not an entire ClimbMix pass, and downloading every shard would not change that.

The budget proposal assumes the course permits the standard nanochat approach
of choosing a model-sized token budget from this corpus. This assumption must
be stated in the report and checked against any course clarification. If the
requirement means every training document, revise the budget/design before
claiming compliance; this proposal does not meet that literal interpretation.

Start by inspecting the existing 75-shard Part 2 cache. Measure token supply
with the actual tokenizer and packing behavior; add shards if needed to avoid
unplanned repetition. Freeze a shard/revision manifest. Keep the designated
validation shard out of training and tokenizer fitting. The current loader
treats the last sorted shard as validation, so explicitly verify its identity
when changing the cache. Do not mix Part 2 and Part 4 caches accidentally.

## Comparisons and scaling prediction

Frame the experiment in parameter count N and training tokens D, rather than
depth. Depth/width are implementation choices for constructing each N. Report
total parameters as well as the code's scaling-parameter count, and explicitly
state which definition is used in every fit; do not substitute one for the
other. The ratio-12 token targets above use scaling parameters, not total N.

A candidate joint loss model is `L(N,D) = E + A*N^(-alpha) + B*D^(-beta)`.
Use the lecture's exact form/conventions when available. A run family with
`D = 12*N_scaling` only samples one path through (N,D), so it cannot reliably
separate model-size and token-budget effects. The earlier one-variable fit is
therefore a budget fallback, not an independent estimate of both exponents.

For a joint study, benchmark first and price a crossed design: three parameter
counts and three shared token budgets, with architecture, tokenizer, context,
data distribution, and evaluation fixed. Choose the numerical N and D targets
after measuring throughput; the nine endpoints are not yet funded/authorized
jobs. Multiple token checkpoints per size reduce cost and show learning curves,
but their observations are correlated. An early checkpoint in a long cosine
schedule is not equivalent to a separately trained short-horizon endpoint;
use a consistent schedule protocol and document that distinction. A small grid
still gives weak support for a five-parameter fit; report sensitivity and avoid
claims of precise exponents. If this does not fit $50, use fixed-D size comparisons
and fixed-N token curves, with an explicitly limited joint prediction, or retain
the ratio-12 path and label its scope honestly. Freeze the final (N,D) prediction
before observing the final model's evaluation.

The following ratio-12 sequence remains the lower-cost fallback:

1. Retrieve Part 2 metrics/configurations before selecting the final combination.
   Prefer the changes supported by those results. Run a short combined pilot
   to check loss stability, memory, attention kernels, and throughput.
2. Train the selected combination at d8, d10, and d12 (reuse a compatible
   completed d12 run if available), with ratio 12 and the same tokenizer,
   corpus distribution, precision, context, and evaluation protocol.
3. On a fixed validation sample, fit the deliberately simple local power law
   `L(N) = A * N^(-alpha)` by regressing log held-out NLL on log scaling N.
   Record its coefficients and d16 prediction before evaluating d16. With only
   three sizes and no loss floor this is a limited local extrapolation, not a
   general scaling law. Bootstrap validation documents to assess evaluation
   uncertainty; this does not capture seed variance or model-form uncertainty.
4. Train the combined d16 and compare observed held-out NLL with the frozen
   prediction (absolute and relative error). Because D also grows with N,
   describe this as scaling along the ratio-12 recipe, not a size-only effect.
5. If throughput leaves enough budget, train an unmodified d16 control with
   matching data, token count, precision, and seed. This isolates the combined
   architecture effect at the final scale. Individual effects come from Part 2;
   they cannot be inferred separately from a single combined final run.

Use a frozen held-out document sample for language-model loss, with exact
targets/bytes held constant across model evaluations. Reserve a separate final
sample for reporting if validation is also used for model selection. Report
bits per byte alongside NLL and run the existing CORE evaluation for downstream
performance; do not fit a smooth loss law directly to discrete question scores.
Keep Part 4 context-task results as a supplementary evaluation, not the main
scaling fit.

For the results table include architecture, total/scaling parameters, tokens,
validation NLL/BPB, CORE, elapsed training time, tokens/second, GPU-hours, and
estimated or actual cost with provenance. Distinguish measured results from
predictions and estimates.

## Ten-question comparison

Prepare a fixed pool of roughly 50 questions across factual completion, simple
arithmetic, short reasoning, grammar, and reading comprehension. Freeze prompts,
answer keys, decoding settings, and scoring before querying the final model.
Evaluate pico and nano with the same few-shot completion format. Select ten
observed nano-correct/pico-incorrect examples for the required table, including
both outputs, but also report the full pool accuracy and reverse cases. Do not
fabricate ten successes if fewer occur, or claim a phase transition from these
two model sizes.

Base-model completion is sufficient for the pretraining comparison. If chat
SFT is desired, apply the same SFT data/procedure to both sizes and report it
as a separate comparison so pretraining gains remain interpretable. The
current pipeline's four-H100 SFT default is outside this proposed setup.

## Budget and execution order

Modal's published H100 rate checked November 5 is $0.001097/second, or
$3.9492/GPU-hour, plus CPU/memory. US$50 therefore buys less than 12.66 H100
hours after overhead. This is a spending ceiling, not a runtime prediction.

Reserve roughly $5 for preparation/pilots, $10 for scaling calibration, $20
for the final combined run, $10 for a matching final baseline if it fits,
and $5 for evaluations/contingency. Reallocate based on measured throughput;
do not interpret these allocations as guaranteed costs.

First validate locally, then prepare/verify data on CPU, then benchmark a
short H100 run after compilation warmup. Project remaining costs from measured
tokens/second plus evaluation overhead, and set per-job timeouts within the
remaining allowance. Prioritize the final model and scaling comparison if the
optional d16 baseline will not fit. d20 is a stretch alternative only if a
measured budget calculation supports it.

The existing runner only exposes baseline/Part 4 workflows. A Part 5 workflow
still needs explicit budget/configuration handling, unique output tags, fixed
evaluation manifests, and prediction artifacts before running this plan.

## Sources

- Assignment: [a3.pdf](../../a3.pdf), Part 5.
- [ClimbMix shuffle repository](https://huggingface.co/datasets/karpathy/climbmix-400b-shuffle).
- [Peri-LN](https://arxiv.org/abs/2502.02732): stability motivation; benefits for this combination remain empirical.
- [RoPE/NoPE hybrid](https://arxiv.org/abs/2501.18795): hybrid positional encoding and local/global attention.
- [Chinchilla](https://arxiv.org/abs/2203.15556): joint model/data scaling motivation, not validation of our ratio 12.
- [Modal pricing](https://modal.com/pricing): live compute rates; account credits/billing were not inspected.
