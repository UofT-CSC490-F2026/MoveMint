# Part 4: literature and experiment rationale

Research date: November 4, 2026. This document supports Part 4 of [the assignment](../../a3.pdf) and complements [the evaluation specification](EVALS.md). It distinguishes published evidence, current implementation, and proposed run settings. It does not report training results or change the runner's defaults.

## 1. Train at 512 tokens, then continue at 2048

**Evidence.** Xiong et al. study short-to-long continual pretraining. Section 4.4 compares a 4096-to-32768 curriculum with long-context training from scratch while holding total training tokens and tokens per gradient update constant. Their experiments include switching after 80% of training; the reported curriculum results motivate testing whether expensive long-context training can be deferred. Their models and positional adjustments differ from ours, so their savings and performance are not predictions for picochat. [Xiong et al., 2024, Section 4.4](https://arxiv.org/html/2309.16039v2#S4.SS4)

**Our choice.** Start at 512, then expand to 2048 as the assignment requests. This creates a clear fourfold input-length change. An 80% short / 20% long token allocation is a literature-informed starting hypothesis, rather than a proven optimum for this model. The current 100 + 25 step allocation has that ratio because both stages process the same tokens per optimizer update.

At a fixed number of tokens, longer full-attention sequences increase attention work. For a batch with `B` tokens and sequence length `L`, the attention-score work scales approximately with `B * L`; moving from 512 to 2048 therefore makes that component about four times larger. This is an analytical estimate, not a fourfold prediction for total runtime: projections, MLPs, kernels, and data loading also contribute.

**Implemented controls.** Both stages use the same model architecture, tokenizer, corpus cache, and 2048-token optimizer batch. With microbatch size one, gradient accumulation is four at sequence length 512 and one at 2048. The second stage restores model weights and optimizer state. Learning-rate, momentum, and weight-decay schedules use the combined step horizon. The upstream loader resumes approximately at a row-group boundary; it does not preserve an exact uninterrupted token stream.

## 2. Retain RoPE, and distinguish extrapolation from adaptation

**Evidence.** Chen et al. introduce positional interpolation for extending RoPE models and identify problems with extrapolating positions beyond the trained range. Their interpolation changes the positional mapping; it is not equivalent to increasing an attention window. [Chen et al., 2023](https://arxiv.org/abs/2306.15595)

Press et al. demonstrate length extrapolation using ALiBi, a different positional mechanism. Their results support studying positional representations explicitly, but do not establish that an unchanged RoPE model will extrapolate equally well. [Press et al., ICLR 2022](https://arxiv.org/abs/2108.12409)

**Our choice.** Keep the vendored model's RoPE frequencies unchanged for the initial experiment. This isolates the basic context-training curriculum without introducing a second positional-method ablation. We do not implement positional interpolation, ALiBi, or Xiong et al.'s adjusted-base-frequency method in Part 4.

Evaluating checkpoint 1 at 1024 or 2048 is explicitly labeled extrapolation. Checkpoint 2 has actually trained at 2048. If extrapolated scores degrade, that is a result to report, not a reason to silently change its positional representation. A RoPE-scaling experiment would need its own explicit configuration and comparison.

## 3. Picochat size and tokenizer

**Current configuration.** Four transformer layers, width 256, four attention heads of dimension 64, full causal attention (`window_pattern=L`), and a requested 4096-token BPE vocabulary. All heads use ordinary multi-head attention here: query and key/value head counts are both four.

Local parameter counting with this checkout and an actual vocabulary size of 4096 gives:

| Parameter group | Count |
|---|---:|
| Input token embeddings | 1,048,576 |
| Value embeddings | 2,097,152 |
| Output head | 1,048,576 |
| Transformer matrices | 3,145,824 |
| Scalars and other small parameters | 34 |
| **Total** | **7,340,162** |

These figures come from `GPT.num_scaling_params()`, not a paper or a completed training run. The actual trained tokenizer may have fewer entries; use the real run's parameter count when reporting results.

**Rationale and limits.** This is a deliberately small experimental model for affordable, repeatable comparisons. Four layers, width 256, head dimension 64, vocabulary 4096, and full attention are engineering choices; the cited papers do not establish them as optimal. Full attention gives every layer access to the selected context length, making the intervention easier to interpret. Keep these choices fixed between checkpoints and across the relevant comparisons.

Train the tokenizer only on training data and reuse it. A smaller vocabulary reduces embedding and output-head size, but can increase tokens per document. Consequently, 2048 tokens does not correspond to a fixed amount of text across tokenizers. Do not compare perplexities across different tokenizers as if they measured the same prediction problem.

## 4. Replace the tiny development budget with an explicit token budget

**Evidence.** Hoffmann et al. show that compute allocation must balance model size and training-token count. Their Table 3 gives roughly 20 tokens per parameter for several projected configurations; Chinchilla itself uses 1.4 trillion tokens for 70 billion parameters. Their study does not validate this ratio for our approximately 7-million-parameter architecture or optimizer. Treat it as a scale reference, not a required minimum or a guarantee of convergence. [Hoffmann et al., 2022, Table 3](https://arxiv.org/html/2203.15556v1)

**Our calculation.** With `B = 2048` tokens per optimizer step:

```text
short_tokens = short_steps * B
continuation_tokens = long_steps * B
total_tokens = (short_steps + long_steps) * B
```

| Profile | Short steps | Additional long steps | Total tokens | Tokens / total parameter |
|---|---:|---:|---:|---:|
| Current development defaults | 100 | 25 | 256,000 | 0.035 |
| Intermediate pilot | 10,000 | 2,500 | 25,600,000 | 3.49 |
| Larger candidate experiment | 60,000 | 15,000 | 153,600,000 | 20.93 |

Twenty times the measured total parameter count is 146,803,240 tokens. The larger candidate rounds upward while preserving an 80/20 split. It is our extrapolation from a literature scale reference, not a published picochat recipe. Upstream also prints a different denominator, `transformer_matrices + lm_head = 4,194,400`; identify the denominator explicitly rather than mixing the two ratios.

**Proposed decision.** Use the intermediate pilot to measure learning, stage-specific step times, and evaluation variance. Consider the larger candidate only after those measurements establish that it fits the allocated runtime and budget. Keep the chosen final horizon fixed for a fresh run; changing it mid-run changes the schedule and the experiment. A time estimate should use measured short-stage and long-stage costs separately, plus setup and evaluation overhead. No dollar estimate is justified by the token ratio alone.

The current 100 + 25 defaults should remain a development check, not be described as a literature-validated final training budget. No defaults have been changed by this research.

## 5. Dataset subset and separation

The implementation requests two training shards and the designated validation shard. The tokenizer reads the training split. Both model stages use the same training cache, and the evaluator reads validation documents. Two shards and ten million tokenizer-training characters are convenience defaults, not choices established by the literature.

Before a larger run, inspect actual tokenized document lengths and usable training-token availability. The upstream best-fit loader packs documents and crops when necessary, so downloaded bytes or shard count do not directly equal usable unique tokens. Report actual steps, token exposures, and observed epochs. If using a larger budget, increase the shard pool or explicitly acknowledge repetition. A packed 2048-token sequence can contain several short documents; it does not necessarily teach a 2048-token dependency within one document.

Evaluation currently restricts itself to documents with at least 2049 tokens. This provides a within-document long-context comparison, but biases the evaluation toward long documents. Removing exact duplicate texts does not remove related sources or guarantee the absence of train/validation near-duplicates.

## 6. Why matched suffix prediction and distant-prefix controls?

**Evidence.** Khandelwal et al. use context ablations, including replacing, dropping, and shuffling preceding text, and measure the resulting perplexity changes. Their experiment is on LSTM language models, so its measured context limits do not transfer to this transformer. The useful precedent is the intervention-based evaluation method. [Khandelwal et al., ACL 2018](https://arxiv.org/abs/1805.04623)

Liu et al. demonstrate that long-context performance depends on where relevant information appears. Hsieh et al.'s RULER further shows why success on one simple retrieval test cannot establish general long-context capability. These motivate narrow claims and more than a nominal input-length check. Our current eval does not reproduce either benchmark or systematically sweep evidence position. [Liu et al., TACL 2024](https://aclanthology.org/2024.tacl-1.9/), [Hsieh et al., COLM 2024](https://arxiv.org/abs/2404.06654)

**Implemented task.** For both checkpoints, score exactly the same final 128 tokens from each selected document at input lengths 512, 1024, and 2048. Report mean token NLL and `exp(NLL)` perplexity. Likelihood scoring directly measures the pretrained model's prediction objective and avoids requiring a tiny base model to follow an instruction template. Teacher forcing supplies earlier target tokens while scoring later ones; this is not free-running generation accuracy.

For longer inputs, replace only the distant prefix with text from another sampled document, preserving the most recent 512-token input window, the targets, and total length. A positive `unrelated_prefix_minus_original_nll` suggests the original distant text was useful. This is our adaptation of the context-ablation idea, not a published benchmark reproduction. The splice is artificial, so a score change may reflect topic or distribution effects rather than factual retrieval.

## 7. Paired uncertainty, sample size, and failure analysis

**Evidence.** Miller recommends analyzing paired differences on shared evaluation examples, reporting uncertainty, accounting for clustered examples, and planning sample sizes using power analysis. This is also the statistical reading linked in Lecture 7. [Miller, 2024](https://arxiv.org/abs/2411.00640), [author's research explanation](https://www.anthropic.com/research/statistical-approach-to-model-evals)

**Our implementation.** Compute each document's checkpoint difference and resample these paired differences as units for a percentile bootstrap interval. The use of 2000 bootstrap resamples is our implementation choice. Report the fraction of improved documents and the five largest regressions alongside averages. Bootstrap resampling does not turn 32 documents into 2000 independent observations, and the interval does not measure variation across training seeds.

For a final comparison, a proposed starting point is `--eval-docs 128`, subject to enough eligible unique documents in the first 2000 validation rows. With 128 target tokens, that scores 16,384 targets per original condition, but the independent resampling units remain the 128 documents. This count is a practical proposal, not a literature-derived power guarantee. Use pilot variance and a predeclared meaningful NLL difference to plan sample size; do not choose examples or stop evaluation just when a desired difference appears. A fixed seed supports reproduction but does not establish robustness across seeds.

The interval assumes documents are independent. If source groupings become available, use grouped analysis or clustered resampling. Treat the several length comparisons as exploratory unless one is designated primary in advance; the current report does not adjust for multiple comparisons.

## 8. Attribution control and reporting

The assignment asks to compare checkpoint 1 and checkpoint 2. Our code does this, but checkpoint 2 has both longer-context exposure and additional training. The difference cannot isolate the effect of the context curriculum.

For a stronger causal comparison, branch from checkpoint 1: continue one copy at 2048 and another at 512, each for the same additional tokens, with the same architecture and corresponding optimizer/schedule state. This control is a proposed additional experiment and is not automatically run. Equal tokens do not imply equal FLOPs, so report both exposure and cost. Xiong et al.'s controlled curriculum comparison provides the relevant experimental precedent. [Xiong et al., 2024, Section 4.4](https://arxiv.org/html/2309.16039v2#S4.SS4)

For the report, state the model/tokenizer configuration, actual token budgets, data subset, stage transition, NLL/perplexity at each length, paired intervals, context-control results, failures, runtime, and limitations. Describe the result as a checkpoint comparison on held-out continuation. Avoid claiming general long-context reasoning, instruction following, or a causal benefit from longer-context training without the corresponding experiments.

## 9. Connection to Part 5

The same held-out task can compare picochat and a larger model if the tokenizer, documents, targets, and scoring protocol are fixed. If tokenizers differ, use a comparison defined on common raw text with an appropriate normalization, such as bits per byte, rather than directly comparing token perplexities.

A single picochat result cannot identify a scaling law. Gather several controlled model-size or training-budget points, make the larger-run prediction before observing its result, and compare prediction with measurement. The current research does not supply a fitted scaling curve or claim emergent abilities for an untrained final model.

## References

1. Xiong, W., et al. (2024). [Effective Long-Context Scaling of Foundation Models](https://aclanthology.org/2024.naacl-long.260/). NAACL 2024. Preprint first released in 2023; Section 4.4 is the curriculum evidence used here.
2. Chen, S., Wong, S., Chen, L., and Tian, Y. (2023). [Extending Context Window of Large Language Models via Positional Interpolation](https://arxiv.org/abs/2306.15595). arXiv:2306.15595.
3. Press, O., Smith, N. A., and Lewis, M. (2022). [Train Short, Test Long: Attention with Linear Biases Enables Input Length Extrapolation](https://arxiv.org/abs/2108.12409). ICLR 2022; preprint first released in 2021.
4. Hoffmann, J., et al. (2022). [Training Compute-Optimal Large Language Models](https://arxiv.org/abs/2203.15556). NeurIPS 2022.
5. Khandelwal, U., He, H., Qi, P., and Jurafsky, D. (2018). [Sharp Nearby, Fuzzy Far Away: How Neural Language Models Use Context](https://arxiv.org/abs/1805.04623). ACL 2018.
6. Liu, N. F., et al. (2024). [Lost in the Middle: How Language Models Use Long Contexts](https://aclanthology.org/2024.tacl-1.9/). TACL 12, 157–173; preprint first released in 2023.
7. Hsieh, C.-P., et al. (2024). [RULER: What's the Real Context Size of Your Long-Context Language Models?](https://arxiv.org/abs/2404.06654). COLM 2024.
8. Miller, E. (2024). [Adding Error Bars to Evals: A Statistical Approach to Language Model Evaluations](https://arxiv.org/abs/2411.00640). arXiv:2411.00640.
9. Linkov, D. [CSC490 Lecture 7: Feature Stores and Evals](<../../Oct 21 - Lecture 7- Feature Stores and Evals.pdf>). Course slides, especially slides 24, 29, and 32. These motivate task relevance, error bars, and failure analysis rather than specific numeric hyperparameters.
