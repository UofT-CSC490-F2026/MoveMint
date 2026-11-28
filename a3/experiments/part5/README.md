# Part 5: final nanochat runs

How the Part 5 models were trained and evaluated. Results and their build scripts are in [`reports/part5/`](../../reports/part5/); the write-up is Section 5 of the [report](../../reports/report.pdf).

## Settings

| Setting | Value |
|---|---|
| Architecture | `final` preset: Peri-LN + RRRN, QK normalization on, `SSSL` windows, 2,048 context |
| Recipe | Ratio 12 tokens per scaling parameter, seed 42, FP8, device batch 32 |
| Data | ClimbMix-400B shards 0–149 for training, shard 06542 for validation |
| Tokenizer | Fresh 32,768-token BPE, SHA-256 `ae73c5f7…c21c2`; every Part 5 run uses this file |
| Calibration | `final-d{8,10,12,14}-s42` on 1×H100 (`final-d12` is the picochat) |
| Nanochat | `final-d20-s42` and `baseline-d20-s42` on a requested 8×H100 (Modal provided 8×H200) |

All runs must share one volume's tokenizer and validation shard, so results stay comparable. Training on another account requires copying `nanochat_cache/tokenizer/` to that account's `nanochat-vol` first.

## Run order

Run from the repository root.

```bash
# 1. Data, tokenizer, then smoke test + d8–d14 pretrain and eval (stops at its budget guard)
modal run --detach a3/nanochat_modal.py::stage_data --num-shards 150
modal run --detach a3/nanochat_modal.py::stage_tokenizer
modal run --detach a3/nanochat_modal.py::run_part5_small --budget-usd 45

# 2. d20 with the final architecture (8 GPUs; in-training validation is off so the prediction can be frozen first)
modal run --detach a3/nanochat_modal.py::stage_d20_pretrain

# 3. Baseline d20: set GPU_PRETRAIN = "H100:8" in nanochat_modal.py
modal run --detach a3/nanochat_modal.py --variant baseline --depth 20 --no-sft

# 4. After the prediction is frozen in reports/part5/data/scaling_prediction_four_point.json,
#    evaluate both d20 models (GPU_PRETRAIN = "H100:1")
modal run a3/nanochat_modal.py::stage_post_pretrain_eval --variant final --depth 20 --device-batch-size 16 --eval-modes core,bpb
modal run a3/nanochat_modal.py::stage_post_pretrain_eval --variant baseline --depth 20 --device-batch-size 16 --eval-modes bpb

# 5. Paired question comparison on final-d12 vs final-d20 (see QUESTIONS.md)
modal run --detach a3/nanochat_modal.py::stage_part5_questions
```

Evaluate every model with the same GPU count and batch size: the number of GPUs changes which validation tokens BPB scores (about 0.005 BPB at d20).

## Where results are stored

| What | Volume (`nanochat_cache/`) | Repo copy (`reports/part5/data/`) |
|---|---|---|
| Final runs: logs, commands, wall times | `part5/final-d*-s42/` | `final-d20/` |
| Checkpoint metadata | `base_checkpoints/{tag}/meta_*.json` | `{baseline,final}-d20/meta_004980.json` |
| CORE per task | `base_eval/{tag}_{step}.csv` | `{baseline,final}-d20/*.csv` |
| Training curves | W&B | `{baseline,final}-d20/history.csv` |
| Scaling fit and frozen prediction | — | `scaling_calibration_four.json`, `scaling_prediction_four_point.json`, `scaling_four_points.csv` (`build_scaling_four.py` re-verifies them) |
| Questions: prompts, responses, grades | `part5/questions_base_v1/` | `protocol.json`, `responses.jsonl`, `grades.json`, `all_answers.csv` |

W&B runs: [final-d20](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat/runs/1cgg7pys), [baseline-d20](https://wandb.ai/erinskim-university-of-toronto/nanochat/runs/14or0x40).

## Record

- The four-point prediction (d20 BPB 0.733810) was frozen at 2026-11-06 02:32 UTC, after d20 training but before any d20 evaluation.
- Measured d20 validation BPB: final 0.743390, baseline 0.741233. CORE: final 0.244628, baseline 0.238619.
- A first smoke test failed because torchrun parsed `--run` as its own option; fixed by passing `--` before the module (commit `b90df7a`).
