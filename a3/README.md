# A3: Pre-training nanochat

This folder contains the Part 2 architecture ablations and the Part 4 context-extension experiments. The assignment handout is [`a3.pdf`](a3.pdf); the project report and build instructions are in [`reports/`](reports/README.md).

## Part 2: Architecture ablations

### Layout

We tested two architecture changes from Part 1. Each one lives in its own folder with its own copy of nanochat, so
neither change can leak into the other's runs.

| Folder | Change | Variants |
|---|---|---|
| [`a3-rope-to-nope/`](a3-rope-to-nope/README.md) | RNoPE-SWA ([Yang et al., 2025](https://arxiv.org/abs/2501.18795)): NoPE on full-attention layers, optional QK-Norm removal | `rnope`, `rnope-swa`, `no-qknorm` |
| [`a3-peri-ln/`](a3-peri-ln/README.md) | Peri-LN ([Kim et al., 2025](https://arxiv.org/abs/2502.02732)): also normalize each attention and MLP output | `peri-ln`, `baseline-lr04`, `peri-ln-lr04` |

Both folders start from the same upstream nanochat commit
([`92d63d4`](https://github.com/karpathy/nanochat/commit/92d63d4)). With no flags, both are stock nanochat, which is
the shared **baseline**. Besides each folder's own change, the only other additions are `--seed`, `--wandb-group` and
final-eval logging to W&B, which both folders have. Both lockfiles pin the same package versions.

Each folder's `nanochat_modal.py` uses the same picochat settings: d12, data:param ratio 12, 75 shards, one H100 with
FP8. Both write to the same Modal volume (`nanochat-vol`) and W&B project (`nanochat`), so data, the tokenizer and
the baseline are shared. W&B groups runs by variant.

### Run order

One-time setup:

```bash
pip install modal && modal setup
modal secret create nanochat-secrets WANDB_API_KEY=...
```

Then, in this order:

```bash
# 1. Data and tokenizer, once for both folders
cd a3-peri-ln
modal run nanochat_modal.py::stage_data
modal run nanochat_modal.py::stage_tokenizer

# 2. Smoke test each folder before spending credits on full runs
modal run nanochat_modal.py::smoke_test --variant peri-ln
(cd ../a3-rope-to-nope && modal run nanochat_modal.py::smoke_test --variant rnope-swa)

# 3. Baseline, once, from a3-peri-ln (it also logs residual norms)
modal run --detach nanochat_modal.py --variant baseline --no-sft

# 4. Peri-LN
modal run --detach nanochat_modal.py --variant peri-ln --no-sft

# 5. RoPE to NoPE
cd ../a3-rope-to-nope
modal run --detach nanochat_modal.py --variant rnope --no-sft
modal run --detach nanochat_modal.py --variant rnope-swa --no-sft
```

`--no-sft` stops after the base-model eval, which is all Part 2 needs. Add `--seed N` to repeat a variant. Seeds only
change weight initialization.

**Run `baseline` only once.** Both folders name it `baseline-d12-s42` on the same volume, so running it from the
second folder would overwrite the first checkpoint. The two baselines are bit-for-bit the same model, so a single
run is the reference for both ablations.

Upstream measures d12 pretraining at about 5 minutes on 8×H100. One H100 gives the same total batch through gradient
accumulation, so expect roughly 8× that per run. Each variant × seed is a separate run.

### Tests

```bash
cd a3-rope-to-nope/nanochat && uv sync --extra cpu --group dev && .venv/bin/python -m pytest tests/test_rnope.py
cd a3-peri-ln/nanochat && uv sync --extra cpu --group dev && .venv/bin/python -m pytest tests/test_peri_ln.py
```

## Part 4: Context extension

Run these PowerShell commands from the repository root. Requires Python 3.11 and Git.

### Setup (once)

```powershell
python -m venv a3/.venv
a3/.venv/Scripts/python.exe -m pip install torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu
a3/.venv/Scripts/python.exe -m pip install -r a3/requirements-local.txt
```

### Run locally

Quick check using synthetic data:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --patch part4 -- --smoke-test
```

Run Part 4, downloading data and preparing the tokenizer on first use:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --patch part4 -- --prepare-data
```

Omit `--prepare-data` on later runs. Local CPU execution is the default.

Customize the training budget:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --patch part4 -- --short-steps 10000 --long-steps 2500
```

Options before `--` configure the runner; options after it configure the experiment.

Edit Part 4 scripts in `a3/experiments/part4/scripts/`; `a3/experiments/part4/part4.patch` holds changes to upstream files. The runner snapshots both into each run's output and copies them into the temporary checkout.

- `--patch baseline`: run unmodified upstream training; pass training options after `--`.
- `--dry-run`: preview the command without starting a run.
- `--patch part4 -- --preflight-only`: validate prepared data, tokenizer, model and eval sample without training; add `--prepare-data` if needed. On Modal, use `--gpu none` for CPU preparation.
- `--data-dir PATH` / `--output-dir PATH`: change local cache/output locations.
- `--help`: show runner options; `--patch part4 -- --help` shows Part 4 options.

### Run on Modal

```powershell
a3/.venv/Scripts/python.exe -m pip install modal
a3/.venv/Scripts/python.exe -m modal setup
a3/.venv/Scripts/python.exe -m modal token info
a3/.venv/Scripts/python.exe a3/run.py --patch part4 --target modal --gpu L4 --timeout 1800 -- --smoke-test
```

After the smoke test succeeds, run with real data:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --patch part4 --target modal --gpu L4 --timeout 7200 -- --prepare-data --short-steps 10000 --long-steps 2500 --eval-docs 128 --eval-scan-docs 10000
```

Local logs and results go to `a3/outputs/TIMESTAMP_PATCH/`; checkpoints go to
`a3/cache/base_checkpoints/`. Modal stores artifacts in the `movemint-a3` volume
and prints a download command when finished.
