# Part 4 evaluation design

The task is held-out document continuation: does the model assign higher probability to the same ending when it can read more preceding text? This is useful for a pretrained language model and directly tests the context-window change. It does not establish instruction-following, factual retrieval, or application-level usefulness.

See [the literature rationale](LITERATURE.md) for primary research supporting the training curriculum, context ablations, paired comparisons, and proposed training budgets.

This design applies [Lecture 7](<../../Oct 21 - Lecture 7- Feature Stores and Evals.pdf>), particularly slides 24 (connect metrics to the use case), 29 (error bars), and 32 (failure scenarios and metric granularity). The specific continuation task, prefix intervention, and bootstrap implementation are our choices, rather than procedures prescribed by the slides.

## Comparison and metrics

Evaluate both saved checkpoints at 512, 1024, and 2048 input tokens. Select 32 unique documents with a fixed seed from eligible documents in the first 2000 validation rows. Each must have at least 2049 tokens. Use a window from the start of each sampled document and score its final 128 target tokens; all six conditions predict exactly those same tokens. Teacher forcing supplies earlier target tokens when scoring later ones. This is suffix likelihood, not free-running generation accuracy.

The defaults above are configurable with `--eval-docs` and `--eval-scan-docs`. The Modal pilot and the fresh 153.6M-token run both use 128 documents from a scan of 10,000 validation rows: preflight found only 81 eligible documents in the first 2000 rows. The scan bound is fixed before training, and the same seed and bound are used for both checkpoints. `preflight.json` records the selected document identities. The larger run reuses the pilot's validation sample; it is not a new untouched test set.

- **Checkpoint comparison:** checkpoint 2 minus checkpoint 1 mean negative log-likelihood (NLL), separately at each input length. Negative is better. The reports designate the 2048-token difference as primary; shorter lengths and controls are exploratory. Perplexity is `exp(mean NLL)`.
- **Context benefit:** short-input NLL minus longer-input NLL within each checkpoint. Positive means additional context helped.
- **Failure analysis:** fraction of documents improved and the five largest document-level checkpoint regressions. Document hashes and validation row indices identify cases for inspection without storing their full text in the report.
- **Uncertainty:** reproducible percentile 95% intervals from 2000 bootstrap resamples of documents. Comparisons resample document-level paired differences, preserving the shared examples. With one document, no interval is reported. Intervals overlapping zero leave the direction uncertain; they are not automatic pass/fail gates.

## Does distant context actually help?

For each input longer than the shortest evaluation length, also replace only its distant prefix with the corresponding prefix of the next sampled document. Keep the most recent shortest-window input, the scored targets, and the total input length unchanged. Run both checkpoints on these controls.

Report `unrelated_prefix_minus_original_nll` with a paired interval and the fraction of documents harmed by replacement. Positive values suggest useful information in the original distant text. Values near zero suggest that extra text may not be helping on these examples; negative values identify harmful or distracting original context. Controls require at least two documents.

This distinguishes longer inputs from helpful longer inputs. However, prefix replacement creates an unnatural boundary, so sensitivity alone does not demonstrate long-range reasoning or factual retrieval.

## Scope and limitations

The short-trained checkpoint's longer evaluations explicitly expand its attention window without updating its weights; these conditions are marked as extrapolation. Both checkpoints use the same tokenizer and dataset cache from the two-stage training run.

Checkpoint 2 receives additional training tokens. A better score cannot isolate the effect of longer-context training from extra training; that requires an additional control continued at the short length for the same token budget. We do not launch that extra training automatically.

Exact duplicate validation documents are excluded from the sampled pool. Related documents can still be correlated. The intervals describe variation across the sampled documents, not training seeds. The sample covers long documents from a bounded validation prefix, rather than the whole corpus or a deployment distribution. Inspect cases and increase `--eval-docs` before drawing strong conclusions.

The synthetic smoke test uses two documents and 32 scored tokens each. Its purpose is execution and regression checking, not measuring quality. We use deterministic likelihood scoring rather than an LLM judge because the ground-truth suffix is available and these are small pretrained models.

Results, protocol details, controls, and limitations are saved in `context_eval.json`. Evaluation runs after both training stages; training-time validation, generation, and unrelated benchmark evaluations remain disabled. The controls add four scored conditions to the six original conditions at the default lengths.
