# A4 Part 3: replicating nanochat's GSM8K RL run

Replicates Karpathy's `scripts/chat_rl.py` run (simplified GRPO on GSM8K, starting from SFT) on our
baseline d20, and analyses which problems the model gets right and wrong during training.
Part 4 reuses the same logging and reward hook.

## Reference run

Karpathy's d20 speedrun ([discussion #1](https://github.com/karpathy/nanochat/discussions/1)) reports
GSM8K (greedy, full test set, `chat_eval`) of **0.0455 after SFT and 0.0758 after RL**. The RL stage ran for
about 1.5 hours on 8xH100 with the default `chat_rl.py` settings. He published one image of the
reward and pass@1/pass@8 curves and no public W&B run.

## Code changes

| File | Change |
|---|---|
| `a3/nanochat/scripts/chat_rl.py` | Per-sample JSONL logs of every rollout and eval sample; extra W&B metrics (`train_accuracy`, `frac_zero_signal_groups`, `frac_truncated`, `frac_no_answer`, `tool_calls_per_sample`); `--reward`, `--num-steps`, `--stop-step`, `--seed`, `--log-tag`, `--output-tag`, `--wandb-project/group/tags`; charts keyed on `step` (`define_metric`); git commit and dirty files in the run config |
| `a3/nanochat/tasks/gsm8k_rewards.py` | Reward registry. `correct` is upstream's reward, unchanged. Part 4 adds entries here |
| `a3/nanochat/tests/test_gsm8k_rewards.py` | Tests that `correct` matches upstream |
| `a4/part3/modal_rl.py` | Modal runner: smoke test on one L4, full run on 8xH100, then greedy GSM8K eval of the RL and SFT models |
| `a4/part3/analyze_rl.py` | Curves, error categories, problem clusters and EDA from the JSONL logs |

With the default flags, training is identical to upstream: the same reward, advantages, loss and
evaluation. The logging only reads values that the loop already computes.

### Per-sample logs

These are written to `$NANOCHAT_BASE_DIR/chatrl_logs/<run>/`:

- `rollouts_rank{r}.jsonl`: one row per sampled training completion, with `step`, `example_idx`
  (index into the seed-42 shuffled GSM8K train split), `sample_idx`, `reward`, `components`, `correct`,
  `advantage`, `pred`, `ref`, `has_marker`, `num_tool_calls`, `num_tokens`, `truncated` and `response`.
- `eval_rank{r}.jsonl`: one row per eval sample (8 samples per test problem every `--eval-every` steps).
- `config.json`: the run's arguments.

One epoch is 7,473 problems × 16 samples, so about 120k rows.

## Running

```powershell
# Start point: Part 2's stock SFT (run dir and tag a4-d20-sft-compare-s42-original, final step 467).
# --base defaults to that run dir; --sft-step is required.
# 1. Smoke test on one L4 (4 steps, tiny eval). Waits and shows errors.
python -X utf8 -m modal run a4/part3/modal_rl.py --sft-tag a4-d20-sft-compare-s42-original --sft-step 467 --run a4-rl-smoke-1 --smoke

# 2. Full replication on 8xH100 (detached; about 1.5 to 2 hours). Commit first.
python -X utf8 -m modal run --detach a4/part3/modal_rl.py --sft-tag a4-d20-sft-compare-s42-original --sft-step 467 --run a4-rl-baseline

# 3. Copy logs and analyse. mkdir first: on Windows `modal volume get` writes a missing destination as a file.
mkdir -p a4/outputs/chatrl_logs/a4-rl-baseline
for f in config.json status.json rl.log eval_rl.log eval_sft.log rollouts_rank{0..7}.jsonl eval_rank{0..7}.jsonl; do python -X utf8 -m modal volume get nanochat-vol nanochat_cache/a4/a4-d20-sft-compare-s42-original/chatrl_logs/a4-rl-baseline/$f a4/outputs/chatrl_logs/a4-rl-baseline/; done
python a4/part3/analyze_rl.py --log-dir a4/outputs/chatrl_logs/a4-rl-baseline --name ours --out a4/part3/figures
```

Other runner flags (added on `a4-p3`):

- `--check-wandb`: CPU-only check that the W&B key in `nanochat-secrets` works.
- `--stop-step 240 --group part4`: stop at a matched step while keeping the 467-step LR schedule.
  `--num-steps` shrinks the schedule, so use it for smoke tests only.
- `--eval-only rl --run <run> --eval-step 240`: greedy GSM8K eval of one checkpoint.
  Use `--eval-only sft --sft-tag <tag>` for an SFT checkpoint.
- Full runs refuse uncommitted `a3/nanochat` changes (line-ending-only differences ignored). The git
  commit and any dirty files go into W&B and `status.json`; runs are tagged with reward, SFT tag@step and base.
- `chat_rl.py` also has `--seed` (0 = upstream seeds), `--stop-step` and `--wandb-group`.

The Part 3 SFT start point is `--base a4-d20-sft-compare-s42-original --sft-tag a4-d20-sft-compare-s42-original --sft-step 467`.
See `CLAUDE.md` §10 for the full commands and the smoke-test checklist.

`--base` selects the run directory under `nanochat_cache/a4/` holding the SFT checkpoint and tokenizer
(default `a4-d20-sft-compare-s42-original`). `--sft-step` is required. `--extra "..."` passes more `chat_rl` flags. The run refuses to reuse an existing `--run` name.

## Analysis

`analyze_rl.py` produces these outputs:

- Reward curve, eval pass@1 and pass@8 over steps, and rollout statistics (length, truncation, and
  groups where all 16 samples got the same reward, which therefore give no gradient).
- Rule-based error categories for every wrong rollout, checked in this order: truncated, no `####`
  answer, format mismatch (numerically equal, e.g. `10.00` vs `10`), sign error, unit or scale error
  (×10, ×100, ×60), stopped at an intermediate result of the reference solution, arithmetic error written
  in the text (not the calculator), no calculator use, copied a number from the question, close (within
  10%), and other wrong reasoning. It also shows how the mix shifts
  from early to late training.
- Problem clusters: keyword topics (percent, fractions, time/rate, money, units, age) and TF-IDF +
  k-means clusters of the question text. Also accuracy by number of reference steps, by division, and
  by cluster and training phase.
- `summary.md` with the tables and one example per error category, plus `problems.csv` and `errors_<run>.csv`.
