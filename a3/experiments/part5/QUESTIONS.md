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

## Completed comparison

Pool/protocol commit: `ff671e1`, saved before generation. Inference app:
`ap-VUMg7qBxHz5g9pCSys1laf`. All 160 responses were generated successfully.
The paired inference script took 12.51 seconds including model loading; the
remote function took 23.32 seconds (approximately $0.03 at the requested
H100 + two CPU cores + 16 GiB rates, excluding startup/idle overhead and not
provider billing readback).

Manual review found pico 36/80 and nano 43/80 correct; 30 both-correct,
13 nano-only, six pico-only, and 31 both-wrong. Delhi was conservatively
accepted as shorthand for New Delhi, so it is not counted as a nano-only win.
The first ten remaining nano-only successes are reproduced in the report.
All 20 arithmetic answers were incorrect for both under this prompt format.

See [the ten-question table](../../reports/part5/QUESTIONS_RESULTS.md),
[all answers and grades](../../reports/part5/data/all_answers.csv), and
[the grading decisions](../../reports/part5/data/grades.json).
The combined PDF includes this subsection; the rest of Part 5 remains pending.

## Try your own questions

From the workspace root in PowerShell, ask nanochat (d20):

```powershell
a3/.venv/Scripts/python.exe -X utf8 -m modal run a3/nanochat_modal.py::stage_base_prompt --depth 20 --prompt "What is the capital of Canada?"
```

For picochat, use the identical command with `--depth 12`. Replace the quoted
question to try other prompts. The answer prints in the terminal. Each call
loads the saved base checkpoint on one GPU; the first call may build the
updated image. It does not train a model or change the saved comparison.
The function has a five-minute timeout.

The same three demonstrations and first-answer-line stopping rule are applied
automatically. Defaults match the comparison: greedy decoding, seed 42 and
64 generated tokens. Optional flags are `--temperature 0.7` and
`--max-tokens 128`; keep them identical across models when comparing results.
