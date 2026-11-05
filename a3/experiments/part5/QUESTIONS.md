# Paired base-model question comparison

Picochat is **final-d12-s42, checkpoint 2520**, with Peri-LN + RRRN and
QK normalization enabled. Nanochat is **final-d20-s42, checkpoint 4980**,
with the same architecture options. Neither is SFT/chat tuned. This comparison
changes parameter count and pretraining-token budget; it does not isolate the
architecture changes, or demonstrate a sudden emergence threshold.

The frozen `questions.tsv` contains 80 questions: 40 factual, 20 arithmetic,
10 reasoning, and 10 short reading questions, with reference answers recorded
before generation. The larger pool gives us an opportunity to find ten actual
nano-correct/pico-incorrect cases; ten are not guaranteed.

Both checkpoints receive the same three Q/A demonstrations followed by each
question. Greedy decoding (temperature 0), seed 42, a 64-token limit, and
first-newline/special-token stopping are identical. Each question starts with
a fresh context. There is no chat template, tool use, resampling, or fine-tuning.
The script saves the complete prompts, pool hash, settings, checkpoint metadata,
first-line answers and raw generated tokens. It does not score the ClimbMix
validation set or expose the deferred d20 scaling target.

Grade first answers against the frozen reference keys, accepting harmless
wording, capitalization, punctuation and number words. Contradictions, mutually
incompatible alternatives, and missing answers are incorrect. Review all 80
pairs; report full-pool accuracy, both-correct, nano-only, pico-only and
both-wrong counts. Select the first ten nano-only successes in pool order if
available. Include both unedited answers and acknowledge the selection.
If fewer than ten qualify, report that outcome rather than inventing examples.

Run from the workspace root:

```powershell
a3/.venv/Scripts/python.exe -X utf8 -m modal run --detach a3/nanochat_modal.py::stage_part5_questions
```

Outputs are under `/vol/nanochat_cache/part5/questions_base_v1/` on
`nanochat-vol`. The one-H100 function has a 15-minute timeout (roughly $1
compute allowance), within the approved $130 total budget. It does not alter
the saved checkpoints or the running calibration sequence.
