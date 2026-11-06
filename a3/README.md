# A3: Pre-training nanochat

Code, experiment notes and the report for CSC490 Assignment 3 ([`a3.pdf`](a3.pdf)).
The compiled report is [`reports/report.pdf`](reports/report.pdf); see [`reports/`](reports/README.md) to rebuild it.

## Layout

| Path | Contents |
|---|---|
| [`nanochat/`](nanochat/) | The single nanochat source tree (upstream [`92d63d4`](https://github.com/karpathy/nanochat/commit/92d63d4)) with our architecture flags and eval scripts |
| [`variants.py`](variants.py) | Named presets (`baseline`, `peri-ln`, `rnope`, `final`, ...) shared by both runners |
| [`nanochat_modal.py`](nanochat_modal.py) | Modal pipeline for Parts 2, 3 and 5 (volume `nanochat-vol`, W&B project `nanochat`) |
| [`run.py`](run.py), [`modal_runner.py`](modal_runner.py) | Local/Modal runner for Part 4 and direct local training |
| [`experiments/`](experiments/) | Design notes per part: [Peri-LN](experiments/part2/PERI_LN.md), [RoPE/NoPE](experiments/part2/RNOPE.md), [Part 4 evals](experiments/part4/EVALS.md), [Part 5 runs](experiments/part5/README.md) |
| [`reports/`](reports/) | LaTeX report, figures, result data and the scripts that build them |
| [`run-data/`](run-data/) | Raw Part 2 and 3 run outputs downloaded from Modal: per-task CORE (`base_eval/`), checkpoint configs, needle evals, hardware logs |
| [`tests/`](tests/) | Runner tests; model tests are in `nanochat/tests/` |

## Architecture flags

All changes are opt-in; defaults are the upstream baseline. Checkpoints store the settings, so eval, SFT and chat only need `--model-tag`.

| Flag | Default | Effect |
|---|---|---|
| `--peri-ln` | off | Also normalize each attention/MLP output, with learned gains |
| `--rope-pattern RRRN` | `R` | Skip RoPE on the `N` layers (aligned with `SSSL`, so full-attention layers are NoPE) |
| `--no-qk-norm` | off | Disable QK normalization |
| `--window-pattern` | `SSSL` (`L` in Part 4) | Attention-window pattern |
| `--seed N` | `42` | Weight initialization only; data order is fixed |

The Part 5 model is the `final` preset: `--peri-ln --rope-pattern=RRRN`, QK normalization on.

## Setup

```bash
pip install modal && modal setup
modal secret create nanochat-secrets WANDB_API_KEY=...
```

Run every command from the repository root. `nanochat_modal.py` reads `GPU_PRETRAIN` (default `H100:1`); set it to `H100:8` for d20 runs.

## Part 2: ablations (d12 picochat)

```bash
modal run a3/nanochat_modal.py::stage_data
modal run a3/nanochat_modal.py::stage_tokenizer
modal run a3/nanochat_modal.py::smoke_test --variant peri-ln          # 60-step check
modal run --detach a3/nanochat_modal.py --variant baseline --no-sft   # once, shared by all ablations
modal run --detach a3/nanochat_modal.py --variant peri-ln --no-sft    # also rnope, rnope-swa, *-lr04
```

`--no-sft` stops after the base-model eval (CORE + BPB). Tags are `{variant}-d{depth}-s{seed}`; rerunning a tag overwrites its checkpoint.
Optional long-range recall test on a finished checkpoint: `modal run a3/nanochat_modal.py::stage_needle_eval --variant rnope-swa` (see [RNOPE.md](experiments/part2/RNOPE.md#needle-in-a-haystack-eval)).

## Part 3: hardware benchmark

```bash
modal run a3/nanochat_modal.py::bench_h100 --steps 250   # also bench_a100, bench_l40s
```

Each trains d12 (`peri-ln` by default) for a fixed number of steps in bf16 with evals and checkpoints off, tagged `{variant}-d12-s42-bench-{gpu}-{steps}steps`.

## Part 4: context extension

Requires Python 3.11.

```powershell
python -m venv a3/.venv
a3/.venv/Scripts/python.exe -m pip install torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu
a3/.venv/Scripts/python.exe -m pip install -r a3/requirements-local.txt modal
a3/.venv/Scripts/python.exe a3/run.py --experiment part4 -- --smoke-test                 # synthetic data
a3/.venv/Scripts/python.exe a3/run.py --experiment part4 --target modal --gpu L4 --timeout 7200 -- --prepare-data --short-steps 10000 --long-steps 2500 --eval-docs 128 --eval-scan-docs 10000
```

On macOS/Linux use `a3/.venv/bin/python` and drop `--index-url`. Options before `--` configure the runner (`--dry-run`, `--variant`, `--data-dir`, `--output-dir`, `--help`); options after it go to `scripts/part4.py`. Each run copies the source tree and saves `source.zip`, its digest, arguments and logs to `a3/outputs/` (local) or the `movemint-a3` volume (Modal). Part 4 uses its own 4,096-token tokenizer and cache.

## Part 5: final nanochat

See [experiments/part5/README.md](experiments/part5/README.md) for the run order, settings and where each result is stored.

## Tests

```bash
a3/.venv/Scripts/python.exe -m pip install pytest
a3/.venv/Scripts/python.exe -m pytest a3/tests a3/nanochat/tests
```

[`nanochat/conftest.py`](nanochat/conftest.py) sets the import path and disables `torch.compile`. CUDA/FlashAttention 3 tests skip on CPU; add `-k peri` or `-k rnope` to run one group.
