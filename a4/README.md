# A4: baseline nanochat pretraining

Uses the existing `a3/nanochat` source and Modal image. The baseline has no
Peri-LN or NoPE changes: d20, seed 42, 2,048-token context, SSSL attention,
tokens-to-scaling-parameters ratio 12, FP8, one H100, device batch size 16.
W&B project: `nanochat-a4`.

## Directory layout

```text
a4/
  part1/
    modal_pretrain.py       # Baseline pretraining (Part One)
  part2/
    modal_sft.py            # Original, OpenMath-only, and combined SFT
    openmath_data.py        # OpenMath formatting and dataset preparation
  tests/
    test_openmath_data.py
    test_sft_adapter.py
  outputs/                 # Local generated files (Git-ignored)
  a4.pdf
  README.md
```

Run commands from the repository root. To run all local tests:

```powershell
a4/.venv/Scripts/python.exe -m unittest discover -s a4/tests -t . -v
```

The runners copy their files into the existing flat `/root/a4/` directory inside
Modal containers. Persistent volume paths and archived checkpoint files retain
their existing names.

## Original SFT versus original SFT + OpenMath

Two fresh runs start from the same pretrained D20 step 4,980, with the same
tokenizer, optimizer warm start, inherited batch sizes and learning rates,
default LR schedule, seed 42, and one epoch through each selected mixture:

| Run tag | Training data | Rows including repetitions |
| --- | --- | --- |
| `a4-d20-sft-compare-s42-original` | Original nanochat: SmolTalk x1, MMLU auxiliary train x3, GSM8K train x4 | 789,759 |
| `a4-d20-sft-compare-s42-original-plus-openmath1m` | The complete original mixture plus the 988,862 prepared OpenMath training examples x1 | 1,778,621 |

OpenMath is mixed into the second run during SFT. Both runs start directly from
the pretrained checkpoint. The combined run has more data and therefore more
optimizer steps; this is a data-addition comparison with the original one-epoch
configuration, rather than a comparison with matched compute.

Both use the unchanged original nanochat validation mixture, with a 524,288-token
budget every 200 steps. Both evaluate the same first 128 GSM8K test questions
before and after training using greedy generation with a 512-token limit.
The original validation mixture includes GSM8K test examples, following upstream;
these metrics reproduce that setup and are not a pristine unseen benchmark.
The earlier OpenMath-only run used a different loss-validation set; compare its
GSM8K accuracy, rather than its validation bpb, with these two runs.

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part2/modal_sft.py --comparison --tag a4-d20-sft-compare-s42
```

[Modal application](https://modal.com/apps/alessiacodes/main/ap-4zg0uO8008zYzVOij96JNC).
The pipeline prepares shared original datasets on CPU, runs both GPU smoke tests,
then launches the two full jobs concurrently, each on one H100. Each run has its
own W&B record and directory under `nanochat_cache/a4/RUN_TAG/`. Check
`status.json`, `manifest.json`, and `sft.log` there. Final checkpoints are under
`chatsft_checkpoints/RUN_TAG/`; each save explicitly commits to `nanochat-vol`.

## OpenMath SFT (Part Two additional-data experiment)

`part2/openmath_data.py` formats NVIDIA OpenMathInstruct-2 as user problem / assistant
`generated_solution\n#### expected_answer`. The selected split is the official
`train_1M` subset. Answers retain mathematical expressions; this is a format
conversion, not a conversion of every MATH answer to a GSM8K numeric answer.
Dataset attribution and license: [NVIDIA OpenMathInstruct-2, CC BY 4.0](https://huggingface.co/datasets/nvidia/OpenMathInstruct-2).

This dataset supplies worked GSM8K and MATH solutions and augmented problems,
making it relevant to the later GSM8K RL task. Its expected-answer field gives
us a consistent final-answer target. For augmented problems these targets are
majority-vote answers, so the conversion preserves the source labels rather
than claiming independent correctness verification.

Submitted application: [OpenMath SFT on Modal](https://modal.com/apps/alessiacodes/main/ap-zjNxkL3zPTPi3ijtN4MGOG).
[W&B full run](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/a4-d20-openmath1m-sft-s42-r2).
The replacement pipeline completed **457 optimizer steps**. Final validation bpb
was **0.1840** (initial 0.5953), and GSM8K accuracy on the fixed 128-question
sample improved from **0/128 to 47/128 (36.72%)**. The model, optimizer and
metadata at step 457 were verified in persistent storage. The first attempt failed during
CPU preparation because Python 3.10 lacks `hashlib.file_digest`; the replacement
uses a tested incremental SHA-256 implementation and reused cached downloads.

The module pins the dataset revision and records hashes and filtering counts.
Repeated normalized problems share a deterministic split (approximately 1% held
out), and complete conversations longer than 2,048 tokens are discarded so the
final answer and end token survive. The train split is shuffled with seed 42.
Examples with empty fields or ambiguous `####` delimiters are rejected.
Prepared counts: **988,862 train / 9,684 validation**, with 750 invalid rows and
704 over-context examples removed. Complete train conversations contain
470,896,024 tokens before best-fit packing/padding. Dataset revision:
`469216e3f46f4dacf476b382e192485ea51a143e`.

```powershell
a4/.venv/Scripts/python.exe -m unittest discover -s a4/tests -t . -p test_openmath_data.py -v
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part2/modal_sft.py --tag a4-d20-openmath1m-sft-s42-r2
```

The detached pipeline prepares data on CPU, passes a four-optimizer-step H100
smoke test, then runs a full epoch from **D20 pretraining step 4,980**. It restores
the nanochat source archived by pretraining and applies a recorded, targeted SFT
adapter. It inherits the pretrained batch sizes and learning rates and retains
the upstream optimizer warm start, LR schedule, assistant-only loss and packing.
Evaluation uses 524,288 held-out OpenMath tokens every 200 steps, replacing the
original much larger validation budget and ChatCORE suite. The first 128 GSM8K
test problems are evaluated before and after SFT with the same greedy 512-token
generation settings. These are preliminary comparisons, not full-test scores.
The original-data SFT comparison is described above. Midtraining remains a
separate experiment.

Persistent paths in `nanochat-vol`:

```text
nanochat_cache/a4/openmath-train_1M-gsm8k-v1/
  train.parquet, val.parquet, manifest.json
nanochat_cache/a4/a4-d20-openmath1m-sft-s42-r2/
  chatsft_checkpoints/a4-d20-openmath1m-sft-s42-r2/
    model_NNNNNN.pt, optim_NNNNNN_rank0.pt, meta_NNNNNN.json
  tokenizer/
  manifest.json, status.json, wandb.json
  prepare.log, sft.log, chat_sft_adapted.py
  gsm8k_before.json, gsm8k_after.json
  pretrain_source.zip, modal_sft.py, openmath_data.py
```

Checkpoints are committed every 250 optimizer steps and at the end. The base
checkpoint is linked for loading and remains in its original directory. SFT
outputs use the new run tag. These checkpoints can initialize RL; the current
SFT script does not implement exact interruption/resume of its data iterator.
Use `status.json` for the final step and completion state. A final model checkpoint
is saved before the after-training GSM8K evaluation; `completed` means both
training and evaluation succeeded. W&B contains metrics; model weights stay in
the Modal volume. The GPU job timeout is 12 hours, not a spend cap.

For later RL/evaluation, set:

```bash
export NANOCHAT_BASE_DIR=/vol/nanochat_cache/a4/a4-d20-openmath1m-sft-s42-r2
uv run python -m scripts.chat_rl --model-tag=a4-d20-openmath1m-sft-s42-r2 --model-step=FINAL_SFT_STEP --run=YOUR_RL_RUN
```

Current d20 launch: [Modal application](https://modal.com/apps/alessiacodes/main/ap-hmzf2pA451LiJ19GaDjMTe),
[W&B run](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/a4-baseline-d20-s42-r2).
The d20 replacement completed 4,980 steps (5,221,908,480 tokens), with final
validation loss 0.740097 bits per byte. The final model, optimizer and metadata
at step 4,980 were verified in persistent storage.
The previous d12 app has stopped, and its checkpoints remain under its original tag.
Check `status.json` for completion and `pretrain.log` for progress.

Run from the repository root, using the existing Modal profile and
`nanochat-secrets` secret (containing `WANDB_API_KEY`):

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part1/modal_pretrain.py --tag a4-baseline-d20-s42-r2
```

The remote pipeline checks the cached A3 dataset and tokenizer, runs a four-step
smoke test under `a4-baseline-d20-s42-r2-smoke-TIMESTAMP`, and starts full pretraining under
`a4-baseline-d20-s42-r2` only if that succeeds. It refuses to overwrite existing run
directories. To launch another fresh attempt, pass a new `--tag`. For only the
smoke test, pass `--smoke-only` with a fresh tag. Full training has a twelve-hour
timeout; it is not a dollar budget.

## Saving and continuing

Persistent Modal Volume: `nanochat-vol`. Each run is stored at:

```text
nanochat_cache/a4/a4-baseline-d20-s42-r2/
  base_checkpoints/a4-baseline-d20-s42-r2/
    model_NNNNNN.pt
    optim_NNNNNN_rank0.pt
    meta_NNNNNN.json
  tokenizer/tokenizer.pkl
  tokenizer/token_bytes.pt
  source.zip
  manifest.json
  wandb.json
  status.json
  pretrain.log
```

Checkpoints are saved every 250 steps and at the final step, with an explicit
Volume commit after each save. We retain intermediate checkpoints, too.
Metadata includes model configuration, training arguments, data-loader position,
and loop state. `manifest.json` records source and tokenizer hashes. `source.zip`
contains the exact nanochat source and A4 runner used by that launch.

W&B records training and validation curves and run configuration; `wandb.json`
contains its URL. **The weights live in Modal, and are not uploaded as W&B
Artifacts.** Keep a second copy of the completed run locally:

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal volume get nanochat-vol nanochat_cache/a4/a4-baseline-d20-s42-r2 ./a4/outputs/a4-baseline-d20-s42-r2
```

The cached dataset is a symlink to the existing A3 data, so it is not a
self-contained dataset backup. The tokenizer and source are independent copies.
Generated `outputs/` files are ignored by Git; do not commit model binaries.

Resume interrupted pretraining from a **complete** checkpoint, for example:

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part1/modal_pretrain.py --tag a4-baseline-d20-s42-r2 --resume-step 250
```

This retains the original training horizon and resumes W&B using the same run ID.
Use the original source and tokenizer when resuming. The runner is intentionally
single-GPU so the optimizer always has the same rank layout. Resume is not a way
to extend an already finished training schedule.

For later SFT/evaluation jobs, mount `nanochat-vol` at `/vol` and set:

```bash
export NANOCHAT_BASE_DIR=/vol/nanochat_cache/a4/a4-baseline-d20-s42-r2
```

Load `--model-tag=a4-baseline-d20-s42-r2` and explicitly pin the final `--model-step`
for reproducible comparisons. In the saved nanochat environment, the existing
SFT script can then load this base checkpoint:

```bash
uv run python -m scripts.chat_sft --model-tag=a4-baseline-d20-s42-r2 --model-step=FINAL_STEP --run=a4-baseline-sft
```

The SFT script writes a separate `chatsft_checkpoints/` directory. Keep the base
checkpoint unchanged so all later experiments can start from the same weights.
Preserve the optimizer: the current SFT script warm-starts it by default.

A4 asks for both SFT and midtraining. This A3 nanochat revision has `chat_sft.py`
and `chat_rl.py` but no separate midtraining script. Midtraining still needs a
separate implementation or a deliberate version choice; `modal_sft.py` implements
only the additional-data SFT experiment.

The runner defaults to d20. Pass `--depth 12` and the original tag when resuming a d12 checkpoint. D20 starts from scratch; d12 weights cannot be resumed into a different architecture.


Restart r2 submits the remote pipeline with spawn and exits the local entrypoint. The detached app owns the pipeline independently of the submitting terminal. The first d20 attempt was cancelled before step 250; r2 starts from scratch.


