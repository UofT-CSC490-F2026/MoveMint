# A3: RoPE to NoPE

The implementation is in the shared [`../nanochat/`](../nanochat/) tree, based on upstream
nanochat commit `92d63d4`. This folder contains notes only. See [`../README.md`](../README.md)
for setup, the common baseline, and the shared Modal pipeline.

[Rope to Nope and Back Again](https://arxiv.org/abs/2501.18795) (Yang et al.) motivates
NoPE on full-attention layers while keeping RoPE on sliding-window layers. This implements
the architecture in picochat; it does not reproduce the paper's results.

## Architecture

- `--rope-pattern` tiles `R` (RoPE) and `N` (NoPE) over layers. The default `R` retains RoPE
  everywhere. Patterns must be nonempty and contain only `R`/`N` (case is normalized).
- `RRRN` aligns with nanochat's default `SSSL` attention pattern. The final layer always uses
  full attention, and becomes NoPE whenever the RoPE pattern contains an `N`.
- `--no-qk-norm` skips normalization of queries and keys and their associated 1.2 scaling.
  The baseline keeps both enabled.
- Flags affect both full forward passes and KV-cache generation, and can combine with Peri-LN.
- Checkpoints store both settings; older checkpoints default to `rope_pattern="R"`, `qk_norm=True`.
  SFT preserves them, and resume rejects architecture changes between stages.
- Nanochat's local attention window is a quarter of its context, rounded to a multiple of 128,
  and its RoPE base is 100,000. These differ from the paper's 4,096-token window and 10,000 base.

## Presets

| Variant | Training flags |
|---|---|
| `baseline` | None |
| `no-qknorm` | `--no-qk-norm` |
| `rnope` | `--rope-pattern=RRRN` |
| `rnope-swa` | `--rope-pattern=RRRN --no-qk-norm` |
| `peri-ln-rnope-swa` | `--peri-ln --rope-pattern=RRRN --no-qk-norm` |

Base training defaults to `--window-pattern=SSSL`. Part 4 defaults to full attention (`L`),
so pass `--window-pattern SSSL` explicitly to test the RNoPE-SWA window arrangement there.
Run the shared baseline once for both ablations. Seeds change initialization, not data order.

Tests live in `../nanochat/tests/test_rnope.py` and `test_architecture_config.py` and cover
layer alignment, normalization, training, checkpoint loading, and KV-cache consistency.

## Needle-in-a-haystack eval

The paper tests long-context recall with Needles and Ruler up to 256k tokens. Picochat trains at a
2,048-token context, so [`scripts/needle_eval.py`](../nanochat/scripts/needle_eval.py) runs a smaller
needle test on base checkpoints, with no retraining. Each trial plants a fact ("The secret code for
Alice is 4821."), follows it with 20 to 1,900 tokens of validation text, and asks the model to complete
the fact. Every variant gets identical trials, and a control prompt with a different code shows how much
the model is guessing. `--distractors K` adds facts about other people to make the task harder.

Run it with `stage_needle_eval` in `../nanochat_modal.py` (see [`../README.md`](../README.md)).
Results are saved on the volume as `needle_eval/{tag}_{step}_k{K}.csv` and logged to W&B as
`{tag}-needle-k{K}`. Tests live in `../nanochat/tests/test_needle_eval.py`.
