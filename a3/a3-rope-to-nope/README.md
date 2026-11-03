# A3: RoPE to NoPE

## Upstream

`nanochat/` is vendored from [karpathy/nanochat](https://github.com/karpathy/nanochat) at commit
[`92d63d4`](https://github.com/karpathy/nanochat/commit/92d63d4) ("clean up fragile code"), with its `.git` removed.
Any diff against that commit is our change.

## Changes

We added the RNoPE-SWA architecture from [Rope to Nope and Back Again](https://arxiv.org/abs/2501.18795)
(Yang et al.) to nanochat as command-line options. With no new flags, the model behaves like upstream nanochat, which
is our baseline.

Upstream nanochat already had sliding-window attention with a 1:3 full-to-window layer ratio (`--window-pattern=SSSL`).
It still used RoPE on every layer and QK-Norm everywhere, so we made both of those switchable.

| File | Change |
|---|---|
| `nanochat/gpt.py` | Added `rope_pattern` and `qk_norm` to `GPTConfig`, added `uses_rope()`, and made RoPE and QK-Norm conditional in `CausalSelfAttention` |
| `nanochat/common.py` | `compute_init()` takes a `seed` argument (default 42) |
| `scripts/base_train.py` | Added `--rope-pattern`, `--no-qk-norm`, `--seed` and `--wandb-group` |
| `scripts/chat_sft.py` | Saves `rope_pattern` and `qk_norm` in checkpoint metadata |
| `tests/test_rnope.py` | New tests for the options above |
| `uv.lock` | Reformatted by a newer `uv`; no package changes |

### Implementation notes

- **`rope_pattern`:** a string of `R` (RoPE) and `N` (NoPE, no positional encoding) tiled across layers. The default
  `R` means RoPE on every layer. `RRRN` lines up with `SSSL`, so sliding-window layers keep RoPE and full-attention
  layers use NoPE.
- **Final layer:** `window_pattern` always forces the final layer to full attention. To match, `uses_rope()` makes the
  final layer NoPE whenever the pattern contains an `N`, so NoPE layers line up with full-attention layers at any depth.
- **`qk_norm`:** when false, attention skips both the RMS norm on queries and keys and nanochat's `* 1.2` scaling.
- **Inference:** the RoPE and QK-Norm checks sit in `CausalSelfAttention.forward`, so training and KV-cache generation
  use the same logic. Both settings are saved in checkpoints, and older checkpoints fall back to the defaults.
- **`--seed`:** this only changes weight initialization. Data order stays the same across seeds, so seed spread
  understates the true run-to-run noise.

### Usage

Add these flags to `scripts/base_train.py`:

| Variant | Flags |
|---|---|
| Baseline | None |
| No QK-Norm | `--no-qk-norm` |
| RNoPE | `--rope-pattern=RRRN` |
| Full RNoPE-SWA | `--rope-pattern=RRRN --no-qk-norm` |

`--window-pattern=SSSL` is the default, so it is not listed. Give each run its own `--model-tag`, or checkpoints
overwrite each other. Use `--seed` for repeats and `--wandb-group` to group runs by variant.

### Tests

```bash
cd nanochat
uv sync --extra cpu --group dev
.venv/bin/python -m pytest tests/test_rnope.py -v
```

The tests cover:

- layer alignment at depths 4 to 20
- default settings and invalid patterns
- skipped rotation on NoPE layers
- the QK-Norm flag
- a training step on all four variants
- KV-cache output against a full forward pass
- the seed argument

### Differences from the paper

This puts the paper's architecture into nanochat at a smaller scale. It does not reproduce the paper's results.

| | Paper | This repo |
|---|---|---|
| Base model | Command R+ | nanochat (`relu²`, value embeddings, Muon optimizer) |
| Sliding window | 4,096 tokens | A quarter of the context, rounded up to a multiple of 128 |
| RoPE base | 10,000 | 100,000 |
| Training | Pretraining, cooldown and long-context SFT | Pretraining |
| Long-context evals | Needles and Ruler, up to 256k | Not included |
