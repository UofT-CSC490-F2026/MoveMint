# A3: Peri-LN

## Upstream

`nanochat/` is vendored from [karpathy/nanochat](https://github.com/karpathy/nanochat) at commit
[`92d63d4`](https://github.com/karpathy/nanochat/commit/92d63d4) ("clean up fragile code"), the same commit as
`../a3-rope-to-nope/`. Any diff against that commit is our change. This folder holds only the Peri-LN ablation, so it
is independent of the RoPE/NoPE work.

## Changes

We added [Peri-LN](https://arxiv.org/abs/2502.02732) (Kim et al.) to nanochat as a command-line option. With no new
flags, the model is upstream nanochat, which is our baseline.

Stock nanochat is Pre-LN: each block computes `x = x + F(norm(x))`. Peri-LN also normalizes the sublayer output,
`x = x + g * norm(F(norm(x)))`, where `g` is a learnable per-channel gain for each attention and MLP sublayer. nanochat
already normalizes the embedding and the final hidden state, so the output norm is the only missing piece.

| File | Change |
|---|---|
| `nanochat/gpt.py` | Added `peri_ln` to `GPTConfig`, the gains `GPT.peri_ln_gains`, the output norm in `Block.forward`, and its init and optimizer group |
| `nanochat/common.py` | `compute_init()` takes a `seed` argument (default 42) |
| `scripts/base_train.py` | Added `--peri-ln`, `--seed` and `--wandb-group`, and logs the residual-stream RMS after each layer at every eval (all variants) |
| `scripts/base_eval.py` | Added `--run` and `--wandb-group`, logs final CORE and bpb to WandB, and puts the model tag in the results CSV name so variants do not overwrite each other |
| `scripts/chat_sft.py` | Saves `peri_ln` in checkpoint metadata |
| `tests/test_peri_ln.py` | New tests for the option |

`--seed` and `--wandb-group` are run plumbing that the Modal script needs. They are the same as in `a3-rope-to-nope`.

### Implementation notes

- **Where the gains live:** `setup_optimizer` sends every `transformer.h` parameter to Muon, which only takes 2D
  matrices. The gains are therefore one flat parameter on `GPT` (viewed as `(n_layer, 2, n_embd)`) in their own AdamW
  group, with the same LR as `resid_lambdas` and no weight decay. It is flat because multi-GPU AdamW shards a parameter
  along its first dimension, which must divide the GPU count (12 layers on 8 GPUs would not).
- **Init:** upstream zero-initializes both output projections (`c_proj`). The norm of an all-zero vector has a huge
  gradient, so with Peri-LN they are initialized like `mlp.c_fc` instead. Gains start at 1.
- **Residual logging:** `resid_rms/layer_XX` and `resid_rms/max` in WandB (and a printed line) at each `--eval-every`.
  Pre-LN residuals usually grow with depth; this is the number to compare against Peri-LN. At init Peri-LN's residuals
  are larger, since every sublayer adds a unit-RMS vector, so look at how they evolve rather than at step 0.
- **Inference:** the output norm sits in `Block.forward`, so training and KV-cache generation use the same code. The
  setting is saved in checkpoints, and older checkpoints fall back to `peri_ln=False`.
- **`--seed`:** this only changes weight initialization. Data order stays the same across seeds.

### Tests

```bash
cd nanochat
uv sync --extra cpu --group dev
.venv/bin/python -m pytest tests/test_peri_ln.py -v
```

## Running on Modal

`nanochat_modal.py` is the same script as in `a3-rope-to-nope` with this folder's variants. Both scripts use the same
`nanochat-vol` volume, so data and the tokenizer are downloaded and trained once and shared. The `baseline` variant is
the same model in both folders (this one also logs residual norms), so run it once, from here.

| `--variant` | `base_train` flags | Purpose |
|---|---|---|
| `baseline` (default) | None | Reference |
| `peri-ln` | `--peri-ln` | The ablation |
| `baseline-lr04` | `--matrix-lr=0.04` | Stability check at 2x the Muon LR |
| `peri-ln-lr04` | `--peri-ln --matrix-lr=0.04` | Same, with Peri-LN |

Run from `a3-peri-ln/`:

```bash
modal run nanochat_modal.py::stage_data                      # once, shared with a3-rope-to-nope
modal run nanochat_modal.py::stage_tokenizer                 # once, shared
modal run nanochat_modal.py::smoke_test --variant peri-ln    # 60 steps on 1 H100
modal run --detach nanochat_modal.py --variant peri-ln --no-sft
```
