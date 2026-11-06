# A3: Pre-training nanochat

This folder contains the Part 2 architecture ablations and the Part 4 context-extension experiments. The assignment handout is [`a3.pdf`](a3.pdf); the project report and build instructions are in [`reports/`](reports/README.md).

## Part 2: Architecture ablations

### Layout

All experiments use the single [nanochat/](nanochat/) source tree, based on upstream commit
[`92d63d4`](https://github.com/karpathy/nanochat/commit/92d63d4). Architecture changes are opt-in flags;
defaults retain the baseline architecture. The variant presets live in [variants.py](variants.py).

| Notes | Change | Variants |
|---|---|---|
| [`a3-rope-to-nope/`](a3-rope-to-nope/README.md) | RNoPE-SWA ([Yang et al., 2025](https://arxiv.org/abs/2501.18795)): NoPE on full-attention layers, optional QK-Norm removal | `rnope`, `rnope-swa`, `no-qknorm` |
| [`a3-peri-ln/`](a3-peri-ln/README.md) | Peri-LN ([Kim et al., 2025](https://arxiv.org/abs/2502.02732)): also normalize each attention and MLP output | `peri-ln`, `baseline-lr04`, `peri-ln-lr04` |

The shared [nanochat_modal.py](nanochat_modal.py) keeps the Part 2 picochat settings: d12,
data:param ratio 12, 75 shards, one H100 with FP8. It uses the existing `nanochat-vol` Modal volume
and `nanochat` W&B project. W&B groups runs by variant. Checkpoints keep their existing names,
`{variant}-d{depth}-s{seed}`; repeating the same tag overwrites its checkpoint.

| Flag | Default | Effect |
|---|---|---|
| `--peri-ln` | Off | Normalize attention/MLP outputs, with learned gains and adjusted initialization |
| `--rope-pattern RRRN` | `R` | Skip RoPE on selected layers; the final layer is NoPE if any `N` is present |
| `--no-qk-norm` | Off | Disable QK normalization and its associated scaling |
| `--window-pattern SSSL` | `SSSL` in base training; `L` in Part 4 | Set the attention-window pattern |
| `--seed N` | `42` | Change weight initialization; data order stays fixed |

Flags can be combined. The `peri-ln-rnope-swa` preset enables all three architecture options.
Eval, SFT, and chat load architecture settings from the checkpoint.

### Run order

Run from the repository root. One-time setup:

```bash
pip install modal && modal setup
modal secret create nanochat-secrets WANDB_API_KEY=...
```

Then, in this order:

```bash
# 1. Shared data and tokenizer
modal run a3/nanochat_modal.py::stage_data
modal run a3/nanochat_modal.py::stage_tokenizer

# 2. Smoke test each variant before full runs
modal run a3/nanochat_modal.py::smoke_test --variant peri-ln
modal run a3/nanochat_modal.py::smoke_test --variant rnope-swa

# 3. Baseline, once
modal run --detach a3/nanochat_modal.py --variant baseline --no-sft

# 4. Peri-LN
modal run --detach a3/nanochat_modal.py --variant peri-ln --no-sft

# 5. RoPE to NoPE
modal run --detach a3/nanochat_modal.py --variant rnope --no-sft
modal run --detach a3/nanochat_modal.py --variant rnope-swa --no-sft
```

`--no-sft` stops after the base-model eval, which is all Part 2 needs. Add `--seed N` to repeat a variant. Seeds only
change weight initialization.

**Run `baseline` only once** for both ablations. All variants log residual norms and final eval metrics.

### Needle-in-a-haystack eval

After a variant's base checkpoint exists, test its long-range recall with no retraining:

```bash
modal run a3/nanochat_modal.py::stage_needle_eval --variant rnope-swa
modal run a3/nanochat_modal.py::stage_needle_eval --variant rnope-swa --distractors 5
```

Run it for `baseline` and every variant you compare, with the same `--distractors`, so they all get
identical trials. Distances too short to hold the distractors (such as 20 with `--distractors 5`) are
skipped. Results go to `needle_eval/{tag}_{step}_k{distractors}.csv` on the volume and to W&B
as `{tag}-needle-k{distractors}`. See [`a3-rope-to-nope/`](a3-rope-to-nope/README.md#needle-in-a-haystack-eval)
for how the eval works.

### Part 3: Hardware benchmark

`bench_l40s`, `bench_a100` and `bench_h100` train d12 for a fixed number of steps on one GPU, with
evals, samples and checkpoints off, to compare throughput and MFU. The variant defaults to `peri-ln`.
Each run gets its own tag, `{variant}-d12-s42-bench-{gpu}-{steps}steps`, so it never overwrites the real
checkpoints. W&B groups them under `hardware-benchmark`.

```bash
modal run a3/nanochat_modal.py::bench_l40s --steps 250
modal run a3/nanochat_modal.py::bench_a100 --steps 250
modal run a3/nanochat_modal.py::bench_h100 --steps 250
```

Add `--device-batch-size N` if a GPU runs out of memory, or `--variant NAME` to benchmark another preset.
FP8 is not enabled, so all three GPUs run the same bf16 matmuls.

Upstream measures d12 pretraining at about 5 minutes on 8×H100. One H100 gives the same total batch through gradient
accumulation, so expect roughly 8× that per run. Each variant × seed is a separate run.

### Tests

No environment variables are needed: [nanochat/conftest.py](nanochat/conftest.py) sets the import path and
turns off `torch.compile`. Install pytest once, plus `modal` to run the Modal runner tests instead of skipping them.

Windows (PowerShell):

```powershell
a3/.venv/Scripts/python.exe -m pip install pytest modal
a3/.venv/Scripts/python.exe -m pytest a3/tests a3/nanochat/tests/test_peri_ln.py a3/nanochat/tests/test_rnope.py a3/nanochat/tests/test_architecture_config.py a3/nanochat/tests/test_needle_eval.py
```

macOS/Linux:

```bash
a3/.venv/bin/python -m pip install pytest modal
a3/.venv/bin/python -m pytest a3/tests a3/nanochat/tests/test_peri_ln.py a3/nanochat/tests/test_rnope.py a3/nanochat/tests/test_architecture_config.py a3/nanochat/tests/test_needle_eval.py
```

Add `-k peri` or `-k rnope` to run one group, or pass `a3/tests a3/nanochat/tests` to run everything. Tests that
need CUDA or FlashAttention 3 skip on CPU, and the sandbox memory-limit test runs on Linux only.

Set up the local environment below first. For direct local base training, presets and individual flags work with
the same runner, for example `a3/.venv/Scripts/python.exe a3/run.py --variant peri-ln -- --depth 4 --disable-compile`.
Training requires prepared data and a tokenizer in the selected cache.

## Part 4: Context extension

Run these PowerShell commands from the repository root. Requires Python 3.11.

### Setup (once)

```powershell
python -m venv a3/.venv
a3/.venv/Scripts/python.exe -m pip install torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu
a3/.venv/Scripts/python.exe -m pip install -r a3/requirements-local.txt
```

On macOS/Linux, use `python3.11 -m venv a3/.venv` and `a3/.venv/bin/python` in place of
`a3/.venv/Scripts/python.exe`. The default macOS torch wheel already runs on CPU, so drop `--index-url`.

### Run locally

Quick check using synthetic data:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --experiment part4 -- --smoke-test
```

Run Part 4, downloading data and preparing the tokenizer on first use:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --experiment part4 -- --prepare-data
```

Omit `--prepare-data` on later runs. Local CPU execution is the default.

Customize the training budget:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --experiment part4 -- --short-steps 10000 --long-steps 2500
```

Options before `--` configure the runner; options after it configure the experiment.

Edit all model and training code in `a3/nanochat/`, including `scripts/part4.py` and `scripts/context_eval.py`.
The runner executes a temporary source copy and saves `source.zip`, its SHA-256 digest, the resolved arguments,
and logs in each run's output. It no longer applies Git patches. Earlier run artifacts and their patch snapshots
remain valid historical records. Part 4's evaluation and literature notes remain in [experiments/part4/](experiments/part4/).

To use the architecture options in the context-extension workflow:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --experiment part4 --variant peri-ln-rnope-swa -- --smoke-test --window-pattern SSSL
```

Part 4 keeps full attention (`L`) by default to preserve the existing experiment. Set `SSSL` explicitly when
testing the RNoPE-SWA window arrangement.

- `--experiment baseline` (default): run base training with baseline architecture unless flags or a variant enable changes.
- `--patch baseline|part4`: accepted as a legacy alias for `--experiment`; it no longer selects a patch file.
- `--dry-run`: preview the command without starting a run.
- `--experiment part4 -- --preflight-only`: validate prepared data, tokenizer, model and eval sample without training; add `--prepare-data` if needed. On Modal, use `--gpu none` for CPU preparation.
- `--data-dir PATH` / `--output-dir PATH`: change local cache/output locations.
- `--help`: show runner options; `--experiment part4 -- --help` shows Part 4 options.

### Run on Modal

```powershell
a3/.venv/Scripts/python.exe -m pip install modal
a3/.venv/Scripts/python.exe -m modal setup
a3/.venv/Scripts/python.exe -m modal token info
a3/.venv/Scripts/python.exe a3/run.py --experiment part4 --target modal --gpu L4 --timeout 1800 -- --smoke-test
```

After the smoke test succeeds, run with real data:

```powershell
a3/.venv/Scripts/python.exe a3/run.py --experiment part4 --target modal --gpu L4 --timeout 7200 -- --prepare-data --short-steps 10000 --long-steps 2500 --eval-docs 128 --eval-scan-docs 10000
```

Local logs and results go to `a3/outputs/TIMESTAMP_EXPERIMENT[_VARIANT]/`; checkpoints go to
`a3/cache/base_checkpoints/`. Modal stores artifacts in the `movemint-a3` volume
and prints a download command when finished. Part 2's pipeline retains `nanochat-vol`; these caches and tokenizers
are separate, since the existing Part 2 and Part 4 configurations use different vocabulary sizes.
