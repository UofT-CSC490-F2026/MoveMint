# A4: baseline nanochat pretraining

Uses the existing `a3/nanochat` source and Modal image. The baseline has no
Peri-LN or NoPE changes: d20, seed 42, 2,048-token context, SSSL attention,
tokens-to-scaling-parameters ratio 12, FP8, one H100, device batch size 16.
W&B project: `nanochat-a4`. Only pretraining runs at this stage.

Current d20 launch: [Modal application](https://modal.com/apps/alessiacodes/main/ap-hmzf2pA451LiJ19GaDjMTe),
[W&B run](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/a4-baseline-d20-s42-r2).
The d20 replacement uses a fresh checkpoint directory; launch is not a completion record.
The previous attempt passed its four-step smoke test. The r2 pipeline repeats that check before full pretraining for 4,980 steps (5,221,908,480 tokens). Smoke-test steady steps took
about 5.5 seconds on one H100, suggesting roughly 8–9 hours with overhead.
The previous d12 app has stopped, and its checkpoints remain under its original tag.
Check `status.json` for completion and `pretrain.log` for progress.

Run from the repository root, using the existing Modal profile and
`nanochat-secrets` secret (containing `WANDB_API_KEY`):

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/modal_pretrain.py --tag a4-baseline-d20-s42-r2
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
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/modal_pretrain.py --tag a4-baseline-d20-s42-r2 --resume-step 250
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
and `chat_rl.py` but no separate midtraining script. Resolve that version/pipeline
difference before Part Two; this pretraining runner does not implement later parts.

The runner defaults to d20. Pass `--depth 12` and the original tag when resuming a d12 checkpoint. D20 starts from scratch; d12 weights cannot be resumed into a different architecture.


Restart r2 submits the remote pipeline with spawn and exits the local entrypoint. The detached app owns the pipeline independently of the submitting terminal. The first d20 attempt was cancelled before step 250; r2 starts from scratch.


