# Peri-LN

Design notes for the Part 2 ablation. The code is in [`nanochat/`](../../nanochat/); setup and run commands
are in the [A3 README](../../README.md).

Enable `--peri-ln` in `scripts.base_train` or `scripts.part4`, or select `--variant peri-ln`
with `a3/run.py` or `a3/nanochat_modal.py`. It can be combined with the RoPE/NoPE and QK-Norm flags.
The default is off, retaining the baseline architecture.

## Architecture

[Peri-LN](https://arxiv.org/abs/2502.02732) (Kim et al.) adds a normalized sublayer output:
`x = x + g * norm(F(norm(x)))`, where `g` is a learned per-channel gain for each attention
and MLP sublayer. Nanochat already normalizes its embedding and final hidden state.

- Gains live on `GPT` as one flat parameter, viewed as `(n_layer, 2, n_embd)`. Block parameters
  go to Muon, which requires matrices; gains instead use AdamW with the residual-scalar LR
  and no weight decay. The flat layout supports optimizer sharding across GPU counts.
- Gains start at one. Output projections use nonzero initialization when enabled, since
  normalizing the baseline's zero-initialized projections would create very large gradients.
- With Peri-LN disabled, no gains enter the state dict and baseline initialization is preserved.
- All variants log residual RMS per layer at validation, along with W&B training/final eval metrics.
- Model configuration is saved in checkpoints and preserved by SFT. Older checkpoints default
  to `peri_ln=False`. Resume rejects switching the setting between stages.

## Presets

| Variant | Training flags |
|---|---|
| `baseline` | None |
| `peri-ln` | `--peri-ln` |
| `baseline-lr04` | `--matrix-lr=0.04` |
| `peri-ln-lr04` | `--peri-ln --matrix-lr=0.04` |
| `peri-ln-rnope-swa` | `--peri-ln --rope-pattern=RRRN --no-qk-norm` |
| `final` (Part 5) | `--peri-ln --rope-pattern=RRRN` |

Run the shared baseline once for both ablations. The LR stability presets apply to base training.
The combined preset is an additional experiment, separate from the individual Part 2 ablations.

Tests live in `nanochat/tests/test_peri_ln.py` and `test_architecture_config.py`.

Peri-LN checkpoints can also be compared on the needle-in-a-haystack recall eval described in
[RNOPE.md](RNOPE.md#needle-in-a-haystack-eval).
