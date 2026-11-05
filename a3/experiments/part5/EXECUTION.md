# Part 5 execution through step 4

The user's November 5 instruction selects steps 1–4 of the supplied
step-by-step guide. This supersedes the earlier d16 proposal for these runs.
Use the existing combined `a3/nanochat` source tree, not another repo copy.

- Architecture: `final` = `--peri-ln --rope-pattern=RRRN`, QK normalization on.
- Context/window: 2048 / SSSL; seed 42; FP8; ratio 12 scaling parameters.
- Calibration sizes: d8, d10, d12, d14, each on one H100.
- Data: 150 ClimbMix training shards plus pinned validation shard 06542.
- Fresh 32768-token BPE trained on up to 2B training characters using the
  original ablation tokenizer code. The user authorized recreating the cache;
  Part 2 checkpoints are not reused. Freeze this tokenizer across all new runs.
- Modal app `nanochat-final`, volume `nanochat-vol`, cache `/vol/nanochat_cache`.
- W&B project `nanochat`, training group `final`; smoke group `smoke`.
- Budget: US$50 total target; sequence guard $45, $5 reserved for preparation
  and overhead. Estimates are not provider billing limits or balance readback.
- Scope ends after all four post-pretrain evaluations. No fit, d20, or SFT.

## Execution order

The original guide assumes a prepared volume. This account had neither that
volume nor its tokenizer, so data/tokenizer preparation precedes the smoke test.
Tokenizer preparation is CPU-only because its code does not use a GPU.

Run from the workspace root:

```powershell
a3/.venv/Scripts/python.exe -X utf8 -m modal run --detach a3/nanochat_modal.py::stage_data --num-shards 150
# Wait for successful data completion before tokenizer preparation.
a3/.venv/Scripts/python.exe -X utf8 -m modal run --detach a3/nanochat_modal.py::stage_tokenizer
# Wait for tokenizer completion, then launch the sequential steps 2 and 4.
a3/.venv/Scripts/python.exe -X utf8 -m modal run --detach a3/nanochat_modal.py::run_part5_small --budget-usd 45
```

The coordinator validates tokenizer vocabulary/hash and validation-shard
identity, runs the combined smoke test and checks that training loss falls,
then runs pretrain followed by full CORE/BPB/sample evaluation for each size.
Training keeps its normal periodic validation; duplicate in-training CORE and
samples are disabled because the separate evaluation stage supplies them.
Each GPU stage is limited to four CPU cores and 32 GiB host RAM. Timeouts
shrink with the remaining runtime-based budget estimate. Failures stop the
sequence; existing final checkpoints/logs are protected against overwrite.

Remote artifacts under `nanochat_cache/part5`:

- `preflight.json`: tokenizer hashes, shard sizes/identity and settings.
- `execution.json`: current stage, completion/failure, runtime/cost estimates.
- `run_log.csv`: accumulated measured results for completed sizes.
- `final-d*-s42/{pretrain,eval}.{log,json}`: raw output, commands and runtime.
- `final-d*-s42/summary.json`: parameter counts, actual tokens, evaluation BPB,
  CORE, throughput, wall times, W&B URLs and configuration.

BPB from the separate evaluation is the scaling target. Training's final BPB
is retained separately because it uses a different evaluation token budget.
Fixed ratio 12 is scaling along a recipe; N and D are not independently varied.
Recreated-tokenizer results are not assumed identical to the historical runs.

## Current preparation record

- Combined runner checks: 16 passed.
- CPU architecture checks: 52 passed; 10 GPU-only checks skipped.
  `TORCHDYNAMO_DISABLE=1` was used locally because Windows lacks `cl`;
  the H100 smoke test retains compilation and FP8.
- W&B login verified; `nanochat-secrets` created without exposing the key.
- Data preparation launched as `ap-PaHrhGMpdDdTjkNooy8js1`.
- Training and evaluation results are pending; no scores are filled from
  estimates. This document will be updated from measured artifacts.
