# Part 5 execution through step 4

## Four-point update and d20 evaluation

D20 evaluation completed successfully (return code 0) in 1,805 seconds.
Final validation BPB is **0.743390**, and CORE is **0.244628**.
The four-point prediction error is +0.009580 BPB (1.29% absolute relative error).
Raw final evaluation artifacts are saved in `reports/part5/data/final-d20/`.
The supplied d20 baseline has CORE 0.238619, a combined-architecture gain of
0.006009 (2.52% relative). Baseline checkpoint BPB and final post-training BPB
use different evaluation protocols, as documented in `reports/part5/RESULTS.md`.

All four calibration models have completed training and final evaluation.
D14 validation BPB is 0.816631 and CORE is 0.161742.
The separately frozen four-point fit uses d8/d10/d12/d14 and predicts d20
BPB **0.733810**. Its freeze timestamp is `2026-11-06T02:32:18.156272+00:00`,
before launching d20 evaluation; the original three-point prediction is retained.
See `reports/part5/SCALING_FOUR_POINT.md` and its data files.

D20 BPB plus full CORE evaluation was launched on one H100, without sampling:

```powershell
a3/.venv/Scripts/python.exe -X utf8 -m modal run --detach a3/nanochat_modal.py::stage_post_pretrain_eval --variant final --depth 20 --device-batch-size 16 --eval-modes core,bpb
```

App: [ap-sp1W9UvSn2obzlsqwrxOK1](https://modal.com/apps/alessiacodes/main/ap-sp1W9UvSn2obzlsqwrxOK1).
It loads checkpoint 4980 and retains the calibration evaluation defaults:
20,971,520 tokens per BPB split and all CORE examples. Logs and runtime are
saved under `part5/final-d20-s42/eval.log` and `eval.json` on the volume.
The historical sections below describe the earlier state at each decision.

## Later authorization: predict before d14 finishes

The user requested starting the scaling fit with completed d8/d10/d12 results.
Those three runs alone were frozen as calibration inputs. A two-parameter
no-floor power law was fitted in log space, using scaling parameters and the
same ratio-12 training recipe. Meta-device models verified target counts
without loading weights or scoring validation data.

Frozen prediction timestamp: `2026-11-06T00:04:03.209363+00:00` (UTC).
Predicted d14 BPB: **0.817979**; predicted d20 BPB: **0.735358**.
D20 leave-one-out sensitivity range: **0.728900–0.743146**, not a confidence
interval. D14 final results were excluded and d20 evaluation remains deferred.
The original prediction must be retained if a separate four-point update is
made. See [prediction and caveats](../../reports/part5/SCALING_PREDICTION.md)
and `reports/part5/data/scaling_prediction_three_point.json` for the full record.

## Later authorization: concurrent d20 training

The user subsequently requested starting d20 before calibration finishes and
explicitly raised the total ceiling to US$130. The existing calibration sequence
continues on one H100. A separate `stage_d20_pretrain` allocates eight H100s,
eight CPU cores and 64 GiB host RAM, with an approximately 2h22m timeout
corresponding to $77 compute plus a $3 overhead reserve within its $80 allowance.
These are runtime-based estimates, not provider billing caps.

The model is `final-d20-s42`, with Peri-LN + RRRN, QK normalization on, 2048
context, SSSL windows, FP8 and ratio 12. It uses the frozen calibration tokenizer
and the same cached data. Start with microbatch 32; only an initial CUDA OOM
before any checkpoint permits one retry at 16, preserving the first logs.
Global batch size and token horizon remain determined by the existing recipe.

In-training validation is disabled for this d20 run, alongside the already
disabled in-training CORE/sampling. This preserves the opportunity to record
the scaling prediction before seeing d20 evaluation scores even if training
finishes first. It does not change training updates. The report must disclose
that training began before the prediction was recorded. The function ends after
saving the checkpoint; it does not run final evaluation or SFT.

```powershell
a3/.venv/Scripts/python.exe -X utf8 -m modal run --detach a3/nanochat_modal.py::stage_d20_pretrain
```

Launch/progress metadata: `/vol/nanochat_cache/part5/final-d20-s42/launch.json`.
Launched app: [ap-ObRZkYvMQ8VuQ0S5VTQepO](https://modal.com/apps/alessiacodes/main/ap-ObRZkYvMQ8VuQ0S5VTQepO).
W&B: [final-d20-s42](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat/runs/1cgg7pys).
The runtime initialized world size 8 and reports NVIDIA H200 hardware. Modal
automatically upgraded the H100 request; its
[GPU documentation](https://modal.com/docs/guide/gpu) states this does not change
the H100 price. Record H200 as actual hardware when reporting runtime/MFU.
Resolved counts: 896,584,946 total / 435,160,240 scaling parameters;
5,221,908,480 training tokens, 4,980 updates, 1,048,576 tokens/global batch,
and two gradient-accumulation steps per GPU at microbatch 32.
Source/launch snapshot: `a3/outputs/part5_d20/` (launch code commit `f135ba7`).
The sections below retain the original steps 1–4 authorization and execution.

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

- Combined runner checks: 17 passed, including the real torchrun parser.
- CPU architecture checks: 52 passed; 10 GPU-only checks skipped.
  `TORCHDYNAMO_DISABLE=1` was used locally because Windows lacks `cl`;
  the H100 smoke test retains compilation and FP8.
- W&B login verified; `nanochat-secrets` created without exposing the key.
- Data preparation completed: 151/151 required files,
  app `ap-PaHrhGMpdDdTjkNooy8js1`.
- Tokenizer preparation completed: 99.82 seconds of BPE training plus
  sanity/compression evaluation, app `ap-UpNjo4tqUDbkVtOWcF7XAJ`.
  Tokenizer SHA256: `ae73c5f7a960edc56022dfd46a653df2b9b38d84456e5e9f48eb5e02a60c21c2`.
- The first smoke attempt caught torchrun abbreviating `--run` as a launcher
  option before model initialization. Fixed by placing `--` before the module
  name; regression tested and committed as `b90df7a`. Failed logs are preserved
  locally and under remote `part5/history`; estimated $0.049 is carried forward
  into the same sequence budget.
- Retried smoke passed: loss 10.396736 to 5.602991; validation BPB
  3.157314 to 1.635844; approximately 510k tokens/second after warmup.
  These are smoke results, not calibration endpoints.
- Active detached sequence:
  [Modal app](https://modal.com/apps/alessiacodes/main/ap-FbAfxJA91eW8EpP1BXvuZN).
  Latest confirmed stage is `d8-pretrain`; the remaining stages follow
  automatically and stop after d14 evaluation.
- [W&B project](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat).
- Local archives/manifests: `a3/outputs/part5_steps1_4/`, including source
  archives before/after the launcher fix and downloaded smoke/preflight records.
- Step 4 is running. Its endpoint BPB/CORE results remain pending; none are
  filled from estimates. Remote `execution.json` and `run_log.csv` are the
  current machine-readable record.
