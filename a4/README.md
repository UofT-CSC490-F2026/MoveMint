# A4: baseline nanochat pretraining

Uses the existing `a3/nanochat` source and Modal image. The baseline has no
Peri-LN or NoPE changes: d20, seed 42, 2,048-token context, SSSL attention,
tokens-to-scaling-parameters ratio 12, FP8, one H100, device batch size 16.
W&B project: `nanochat-a4`.

## Directory layout

```text
a4/
  part1/
    modal_pretrain.py       # Baseline pretraining (Part One)
  part2/
    modal_sft.py            # Original, OpenMath-only, and combined SFT
    openmath_data.py        # OpenMath formatting and dataset preparation
    ultrachat_data.py       # UltraChat filtering and dataset preparation
    modal_eval.py           # Full chat_eval on SFT runs; CORE on the pretrained baseline
  tests/
    test_openmath_data.py
    test_sft_adapter.py
    test_sdpo.py
    test_sdpo_distributed.py
  part5/
    sdpo.py                # Successful-peer SDPO trainer
    modal_sdpo.py          # SFT selection, preflight, multi-GPU smoke and training
    hypothesis.md          # Commit to GitHub before experiments
  outputs/                 # Local generated files (Git-ignored)
  a4.pdf
  README.md
```

Run commands from the repository root. To run all local tests:

```powershell
a4/.venv/Scripts/python.exe -m unittest discover -s a4/tests -t . -v
```

## Successful-peer SDPO (Part Five)

### Verified external D32 guidance and the frozen-D20 anchor

`part5/opd.py` implements a controlled pair from **combined SFT step 1123**:
verified frozen-D32 guidance with anchor weight 0 versus 1. Both use teacher
weight .1, current-student rollouts, conservative optimization, and **no
correctness-based RL loss**. The D32 answer is checked on each training
question; external guidance is applied only when that answer passes. Its
solution is not inserted into the scoring prompt. The anchor is an immutable
copy of starting combined SFT, applied to all generated student positions.

The official teacher is `karpathy/nanochat-d32`, **SFT step 650**, pinned at
`016dba034c9c0ca9033ad1bc721bceff54680600`. The runner downloads it rather than
pretraining D32. It restores the historical architecture, strictly loads
weights, hashes artifacts, and checks teacher/anchor received no gradients
and did not change. The 65536-versus-32768 tokenizer mismatch is handled by
an explicitly approximate byte-prefix-aligned, shared-token-plus-OTHER KL.
This retains unmatched probability mass but skips unaligned positions; it is
not exact full-text KL or a reproduction of GOLD. See
[the experiment plan and literature](part5/external_plan.md).

```powershell
# Download + two-batch, two-H100 technical smoke only (default).
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_opd.py --prefix a4-d20-d32-opd-v1
# After the hypothesis is committed to GitHub: fresh smoke + both 20-batch pilots.
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_opd.py --prefix a4-d20-d32-opd-pair-v1 --no-smoke-only
a4/.venv/Scripts/python.exe -m unittest a4.tests.test_opd a4.tests.test_sdpo a4.tests.test_sdpo_distributed -v
```

Both pilots use two H100s (four total if concurrent), global 16 questions,
16 samples/question, and the same held-out 256 train questions. Evaluate every
five batches; stop after two evaluations at least four answers below SFT.
Checkpoint zero remains eligible, and validation ties retain the earlier
checkpoint. No full epoch starts automatically. Run roots are
`nanochat_cache/a4/PREFIX-{guidance,anchored}`, with teacher artifacts under
`nanochat_cache/a4/teachers/`. Selected/final steps are separate in
`result.json`; `teacher_checks_rankN.jsonl` records per-question verification.

Implementation validation: **39 relevant local tests passed**. The
[two-H100 smoke run](https://modal.com/apps/alessiacodes/main/ap-bNekghuUehSOsKYoEhn8FE)
`a4-d20-d32-opd-check-v1-smoke` completed two actual optimizer updates,
exercised both the D32 loss and anchor loss, verified student replicas,
verified frozen teacher/anchor parameters and gradients, and saved both
optimizer shards. It generated 100,398 student tokens and 4,158 teacher
gate-check tokens. Its four-question technical validation scored 0/4 for
both initial models; this is not a performance pilot or full-test result.
The experiment plan was committed and pushed before the smoke run as
[`cdea064`](https://github.com/UofT-CSC490-F2026/MoveMint/commit/cdea064).
The two 20-batch pilots were submitted under prefix
`a4-d20-d32-opd-pair-v1`.
[Pilot/evaluation workflow](https://modal.com/apps/alessiacodes/main/ap-cXBfcwdBUBx0euo77zL8jp).
After the repeated smoke check, they run concurrently on two H100s each.
The pipeline then evaluates each validation-selected checkpoint on all 1,319
GSM8K test questions (one H100 per evaluation) and writes `summary.json` and
`opd_results.tex` under `nanochat_cache/a4/opd-suites/PREFIX/`.
Test selection is checked against the saved validation result; checkpoint
zero is evaluated when SFT remains best. No full epoch starts automatically.

An active hidden local collector polls the suite once per minute, fetches
finished metadata to `a4/outputs/opd-suites/PREFIX/`, installs only the generated
`a4/report/opd_results.tex` fragment, and rebuilds `a4/report/build/a4.pdf`.
Its logs and completion status are in that output directory. To collect or
restart watching manually:

```powershell
a4/.venv/Scripts/python.exe -X utf8 a4/part5/collect_opd.py --prefix a4-d20-d32-opd-pair-v1 --watch --build-report
```

### Stabilized full runs and full GSM8K evaluation

The successful-attempts full run `a4-d20-sdpo-successes-full-v1` started
from combined SFT step 1123 and early-stopped at batch 200. Its 64-question
SDPO-held-out validation score was 43.75% initially, peaked at 50.00% at
batch 20, and ended at 29.69%. These are validation scores, not full-test scores.
It completed 200 updates, generated 10,275,282 tokens, and took 91.60 minutes
on four H100s. [W&B](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/1zfubgg6).

The `::full` entrypoint retains the successful-attempts pilot settings,
including `rl_weight=0`, positive feedback, conservative learning rates,
gradient clipping, 64-question validation holdout, and early stopping. It
targets one epoch, saving/evaluating every 20 batches. It runs a fresh
distributed smoke test before starting from the selected SFT weights.
Unlike the older `::main` defaults, this uses the stabilized configuration.

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_sdpo.py::full --tag a4-d20-sdpo-original-successes-full-v1 --sft original --sft-step 467 --gpus 4
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_gsm8k.py
```

The original-SFT run uses completed checkpoint 467 (SmolTalk + MMLU + GSM8K).
[Training application](https://modal.com/apps/alessiacodes/main/ap-htfpgnDNqpNLyVL5ueJR6u).
The inference-only evaluator uses one H100, sequentially evaluates combined
SFT 1123, SDPO 20 (chosen by validation), and SDPO 200 on all 1,319 GSM8K
test questions, and preserves individual responses. Decoding is greedy with
256 new tokens, one attempt, and no peer feedback. Results live under
`nanochat_cache/a4/sdpo-eval/combined-sdpo-full-test-v1/` as `results.json`,
`status.json`, and `sft.json`, `sdpo_best.json`, `sdpo_final.json`.
[Evaluation application](https://modal.com/apps/alessiacodes/main/ap-tguIwKyXTp1r4HAfd3SdJL).
Use a fresh `--tag` to rerun evaluation; existing folders are refused.

The Part Five draft is [report/part5.tex](report/part5.tex), included by
[report/a4.tex](report/a4.tex). Build with
`latexmk -pdf -interaction=nonstopmode -halt-on-error -outdir=build a4.tex`
from `a4/report`. Pending test scores and the separate RL comparison are
explicitly identified in the draft.

### Pure-SDPO stability pilots

The initial failure is followed by four bounded, **pure-distillation** pilots
(`rl_weight=0` in every variant). Correctness selects successful peer solutions;
it is not an additional reward-gradient objective. The
[pilot plan](part5/pilot_plan.md) was committed as
[`bb6cca2`](https://github.com/UofT-CSC490-F2026/MoveMint/commit/bb6cca2)
and pushed before launch. [Pilot Modal application](https://modal.com/apps/alessiacodes/main/ap-q7zUPdnk9ZhsRmPsdDS1VD).

The four variants compare current versus EMA teachers and failed-only versus
successful-and-failed attempt distillation. All use positive peer wording,
10x lower learning rates, a further 10x reduction for auxiliary parameters,
gradient clipping at norm 1, and the original 467-step learning-rate horizon.
Each starts fresh from combined SFT step 1,123, uses one H100, and stops after
at most 15 batches. Up to four pilots run concurrently after a shared smoke test.
No full training run starts automatically.

Evaluation occurs initially and every five batches on the same last 64
seed-42-shuffled GSM8K train questions, excluded from all SDPO rollouts. These
may have been seen during SFT; this is a holdout from SDPO training. The GSM8K
test set is not evaluated during the pilots. A drop of at least 8/64 correct
answers (12.5 percentage points) from the initial held-out score stops a pilot.
Final/stopped checkpoints include optimizer state and, when used, EMA teacher
weights (`teacher_NNNNNN.pt`).

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_sdpo.py::pilots --prefix a4-d20-sdpo-pilot-v1 --max-steps 15
```

Pilot tags are the prefix plus `-conservative`, `-ema`, `-successes`, and
`-ema-successes`. Scalar logs and `gsm8k_train_holdout_NNNNNN.json` are saved in
each run root. The suite's final summary is written to
`nanochat_cache/a4/sdpo-pilots/PREFIX/results.json`.

| Pilot | W&B |
| --- | --- |
| Conservative optimization | [sgbpatpu](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/sgbpatpu) |
| EMA teacher | [mugk5tya](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/mugk5tya) |
| Include successful attempts | [47710j5c](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/47710j5c) |
| EMA + successful attempts | [yaa79j2j](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/yaa79j2j) |

Fetch and compare small pilot metadata files without downloading weights:

```powershell
a4/.venv/Scripts/python.exe -X utf8 a4/part5/summarize_pilots.py --fetch
```

### Earlier stopped runs and trainer conventions

Stopped four-H100 run: `a4-d20-sdpo-original-openmath-ultrachat-s42-4gpu-r2`,
starting fresh from original + OpenMath + UltraChat SFT step **1,123**.
[Modal application](https://modal.com/apps/alessiacodes/main/ap-ohQnjyPotUL8Z8wpveDfBC)
and [W&B run](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/9z1yurh2).
The distributed smoke test passed two updates, including a batch with three
idle ranks, checked replica parameter samples, and saved all four optimizer
shards. The full run then started with global batch 16, 16 peers per question,
SDPO weight 1, and RL weight 0. It was stopped at the user's request after
accuracy fell from **40/128 (31.25%) to 2/128 (1.56%)** at batch 60.
The last downloaded training record is batch 81 (66 optimizer updates).
The preserved batch-60 checkpoint has 47 optimizer updates and all four shards.
See [the investigation](part5/investigation.md) for output analysis, exact
optimizer settings, and inference-only diagnostics. No replacement training
was launched; the original SFT checkpoint is unchanged.
Initial full-run accuracy was 31.25%. The first full-size batch reproduced the
single-GPU run's reward, KL, and token counts. Subsequent steps initially took
about 26–29 seconds each, suggesting roughly 4–5 hours including evaluation
and checkpoint overhead; this is an early estimate, not a completion guarantee.

Submitted run: `a4-d20-sdpo-original-openmath-ultrachat-s42-r2`, starting from
original + OpenMath + UltraChat SFT step **1,123**, with SDPO weight 1 and RL
weight 0. [Modal application](https://modal.com/apps/alessiacodes/main/ap-aQl0YOxNuI581pRGxArdJD)
and [W&B run](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/jlmszcwj).
The two-step H100 smoke test passed: one actual optimizer update, one correctly
skipped no-peer batch, and model/optimizer checkpoints plus final evaluation.
The full job then started independently from SFT. It was **cancelled at the
user's request** after early timing indicated roughly 14–16 hours for the full
epoch, exceeding its 12-hour job timeout. Initial 128-question greedy accuracy
was 31.25%; no completed full-run result is available. The hypothesis was verified on
GitHub before launch. Two startup issues were fixed before this run: the Modal
companion-module import path and the tokenizer's required assistant placeholder
in teacher prompts. Regression tests cover both fixes.

`part5/sdpo.py` implements an adaptation of
[SDPO](https://arxiv.org/abs/2601.20802): sample a group of student attempts on
each GSM8K train question, check final answers with nanochat's existing verifier,
and condition the current model on the shortest successful peer. For each failed
attempt, minimize the full-vocabulary reverse KL between the ordinary student
and the feedback-conditioned teacher at the original attempt's prefixes. Teacher
predictions have no gradients. This trains on the failed student's trajectory;
it does not SFT on the successful peer's tokens. Final-answer verification does
not prove that a peer's intermediate reasoning is correct.

The teacher and student share current parameters, which remain fixed throughout
each rollout/update batch. There is no EMA teacher or JSD stabilization: this is
the simple reverse-KL SDPO variant. Prompt and calculator-forced tokens are
excluded from loss. Like upstream `Engine.generate_batch`, terminal tokens are
omitted from training trajectories. Failed attempts without a successful peer
are skipped; complete teacher prompts/attempts exceeding context are also skipped,
without truncating the peer's final answer. An entirely inactive step skips the
optimizer, preventing momentum or weight decay from changing weights without
supervision. Only failed attempts are distilled; all-success groups have no SDPO
update either.

Multi-GPU support uses one `torchrun` process per GPU and nanochat's native
distributed Muon/AdamW optimizer, without an additional DDP gradient reduction.
Whole question groups are sharded across ranks, so all 16 peers for a question
remain together. The default **4 H100s** each process four of the **16 global
questions per step**; this preserves the original batch size, step count, and
per-question sampling seeds. Global token counts normalize each loss, with a
world-size factor compensating for the optimizer's gradient averaging. Idle
ranks contribute zero gradients and still join the update; globally inactive
batches skip on every rank. Evaluation is also sharded and gathered into the
original question order. Only rank zero writes shared metrics and logs to W&B.

Choose the SFT initialization independently of the SDPO output tag:

| `--sft` preset | SFT run tag | SFT data |
| --- | --- | --- |
| `original` | `a4-d20-sft-compare-s42-original` | SmolTalk conversation + MMLU + GSM8K |
| `openmath` | `a4-d20-openmath1m-sft-s42-r2` | OpenMath math-only |
| `original-plus-openmath` (default) | `a4-d20-sft-compare-s42-original-plus-openmath1m` | Original mixture + OpenMath |
| `original-plus-ultrachat` | `a4-d20-sft-compare-s42-original-plus-ultrachat` | Original mixture + UltraChat |
| `original-plus-openmath-plus-ultrachat` | `a4-d20-sft-compare-s42-original-plus-openmath-plus-ultrachat` | Original mixture + OpenMath + UltraChat |

Alternatively, pass `--sft-tag YOUR_CUSTOM_SFT_TAG` to override the preset. The
Modal runner expects its run root at `/vol/nanochat_cache/a4/SFT_TAG`, with
`chatsft_checkpoints/SFT_TAG`, `tokenizer`, `task_data`, and
`pretrain_source.zip`, following the Part Two runner. The standalone trainer
accepts `--sft-root` separately for other layouts. Each choice uses its own
tokenizer and frozen nanochat source; it does not silently use a different model
or the current local nanochat checkout.

By default, the runner reads `final_step` only from a **completed** SFT run's
`status.json`. Pass `--sft-step N` to pin a particular checkpoint, including an
intermediate checkpoint from an unfinished run. Model and metadata must both
exist; missing steps fail CPU preflight rather than falling back to another run.
The resolved step, tokenizer hashes, frozen-source hash, script hashes, and
command are archived in `manifest.json`.

**Before experiments:** review and commit `part5/hypothesis.md` to GitHub, as
required by the handout. No experiment has been run merely by adding these files.
Importing the runner does not commit or launch jobs.

Smoke-only launch, using math-only SFT:

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_sdpo.py --tag a4-d20-sdpo-openmath-check --sft openmath --sft-step 457
```

For original SFT + UltraChat + OpenMath, use its named preset and the documented
final checkpoint (step 1,123):

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_sdpo.py --tag a4-d20-sdpo-openmath-ultrachat-check --sft original-plus-openmath-plus-ultrachat --sft-step 1123
```

Request four H100s and automatically start the full run after its distributed
smoke test passes:

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_sdpo.py --tag a4-d20-sdpo-original-openmath-ultrachat-s42-4gpu --sft original-plus-openmath-plus-ultrachat --sft-step 1123 --gpus 4 --no-smoke-only
```

`--gpus` supports 1, 2, 4, or 8 (default 4). The global `--examples-per-step`
must be divisible by the GPU count. Actual GPU allocation depends on account
quota and capacity.

`--smoke-only` defaults to true. CPU preflight validates the checkpoint and
prepares GSM8K, then a separate two-step H100 smoke run exercises generation,
loss, optimizer, checkpoint save, and before/after evaluation. It uses the chosen
peer count and generation budget, one question per rank per step, at least one
eval question per rank, and no W&B. It also checks sampled parameters agree
exactly across replicas after training and verifies every optimizer shard exists.
If no optimizer update is possible (e.g. no successful peers), the
smoke run fails instead of claiming backward was tested. Full training remains
unlaunched. The original output tag remains `prepared`; use a fresh tag for a
subsequent launch.

Full run from the combined math/conversation SFT:

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part5/modal_sdpo.py --tag a4-d20-sdpo-combined-s42 --sft original-plus-openmath --no-smoke-only
```

This performs CPU preflight and a separate smoke run before starting full
training. Both smoke and full training load the same resolved SFT checkpoint;
full training never starts from smoke weights. Existing output directories are
refused. The GPU timeout is twelve hours, not a spending cap.
Automatic retry/resume is not implemented. Optimizer states are saved for
inspection, but exact interrupted-run continuation is not supported.

Defaults: one epoch, 16 questions per optimizer step, 16 attempts per question,
generation batch 8, 256 generated tokens, temperature 1, full-policy sampling
without top-k, and training microbatch 1 to limit full-logit memory. Learning
rates and linear decay follow `chat_rl.py` defaults, with a fresh optimizer.
Sampling without top-k differs from upstream RL's default top-k=50. For a
controlled RL comparison, use the same sampler in both runs. The standalone
trainer exposes `--top-k`, `--temperature`, learning rates, seed, and save/eval
cadence; the Modal CLI exposes common experiment options and `--max-steps`.

Ablation options (use a fresh output tag and the same pinned SFT step):

| Options | Experiment |
| --- | --- |
| Defaults: `--sdpo-weight 1 --rl-weight 0` | Peer-solution SDPO |
| `--feedback outcome` | Same peer eligibility, but outcome-only teacher context |
| `--rl-weight 1` | SDPO plus mean-centered final-answer policy gradient |
| `--sdpo-weight 0 --rl-weight 1` | RL-only control in the same runner |

The two loss terms are independently normalized over their eligible sampled
tokens across the whole optimizer batch; weights are coefficients, not mixing
probabilities. RL covers all attempts, including groups without a peer, although
uniform-reward groups have zero mean-centered advantage. This control shares
upstream's policy-gradient idea, but does not claim to reproduce every detail of
upstream's per-microbatch normalization or pass@k evaluation.

W&B project: `nanochat-a4`. The run logs training reward, reverse KL, successful
peer group fraction, eligible attempt fraction, context skips, generated tokens,
actual updates, and elapsed training/evaluation time. `metrics.jsonl` records
the same scalar metrics locally; `attempts.jsonl` records up to two attempts and
their teacher prompts per step per rank (`attempts_rankN.jsonl` for multi-GPU).
Greedy GSM8K accuracy on the fixed first 128
test questions is measured before, every 60 steps, and after training, always
without peer feedback. JSON files preserve individual eval responses. This is
preliminary test monitoring, not a clean validation split for hyperparameter
selection; the original SFT validation mixture already includes GSM8K test
examples as noted below. Use a train-held-out validation protocol for extensive
tuning and report this limitation in final comparisons.

Persistent output under `nanochat_cache/a4/SDPO_TAG/`:

```text
manifest.json, config.json, status.json, result.json, wandb.json
prepare.log, sdpo.log, metrics.jsonl, attempts.jsonl, gsm8k_NNNNNN.json
tokenizer/, pretrain_source.zip, sdpo.py, modal_sdpo.py, hypothesis.md
chatrl_checkpoints/SDPO_TAG/model_NNNNNN.pt
chatrl_checkpoints/SDPO_TAG/meta_NNNNNN.json
chatrl_checkpoints/SDPO_TAG/optim_NNNNNN_rankN.pt  # one optimizer shard per rank
```

Checkpoints are saved every 60 steps and at the end, with a barrier after saving
every optimizer shard and an explicit rank-zero volume commit.
Checkpoint numbers count completed rollout/update batches; skipped batches are
counted there, while `updates` records actual optimizer calls. `completed` means
final checkpoint verification and final evaluation both succeeded. SFT inputs
are not overwritten. For later nanochat loading, point `NANOCHAT_BASE_DIR` to the
SDPO run root and use source `rl`, the SDPO tag, and its explicit final step.

Local peer-selection tests run without PyTorch. Numerical loss/gradient and toy
training-loop tests require CPU PyTorch and otherwise report skips:

```powershell
a4/.venv/Scripts/python.exe -m unittest a4.tests.test_sdpo -v
a4/.venv/Scripts/python.exe -m unittest a4.tests.test_sdpo_distributed -v
```

The distributed CPU test uses two real Gloo processes to check that an idle
rank and unequal token counts produce the same update as one global batch.

The runners copy their files into the existing flat `/root/a4/` directory inside
Modal containers. Persistent volume paths and archived checkpoint files retain
their existing names.

## Original SFT versus original SFT + OpenMath

Two fresh runs start from the same pretrained D20 step 4,980, with the same
tokenizer, optimizer warm start, inherited batch sizes and learning rates,
default LR schedule, seed 42, and one epoch through each selected mixture:

| Run tag | Training data | Rows including repetitions |
| --- | --- | --- |
| `a4-d20-sft-compare-s42-original` | Original nanochat: SmolTalk x1, MMLU auxiliary train x3, GSM8K train x4 | 789,759 |
| `a4-d20-sft-compare-s42-original-plus-openmath1m` | The complete original mixture plus the 988,862 prepared OpenMath training examples x1 | 1,778,621 |

OpenMath is mixed into the second run during SFT. Both runs start directly from
the pretrained checkpoint. The combined run has more data and therefore more
optimizer steps; this is a data-addition comparison with the original one-epoch
configuration, rather than a comparison with matched compute.

Both use the unchanged original nanochat validation mixture, with a 524,288-token
budget every 200 steps. Both evaluate the same first 128 GSM8K test questions
before and after training using greedy generation with a 512-token limit.
The original validation mixture includes GSM8K test examples, following upstream;
these metrics reproduce that setup and are not a pristine unseen benchmark.
The earlier OpenMath-only run used a different loss-validation set; compare its
GSM8K accuracy, rather than its validation bpb, with these two runs.

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part2/modal_sft.py --comparison --tag a4-d20-sft-compare-s42
```

[Modal application](https://modal.com/apps/alessiacodes/main/ap-4zg0uO8008zYzVOij96JNC).
The pipeline prepares shared original datasets on CPU, runs both GPU smoke tests,
then launches the two full jobs concurrently, each on one H100. Each run has its
own W&B record and directory under `nanochat_cache/a4/RUN_TAG/`. Check
`status.json`, `manifest.json`, and `sft.log` there. Final checkpoints are under
`chatsft_checkpoints/RUN_TAG/`; each save explicitly commits to `nanochat-vol`.

## Original SFT + UltraChat (Part Two additional-data experiment)

A third data-addition run from the same pretrained D20 step 4,980, with the same settings, validation
mixture and paired 128-question GSM8K evaluation as the two runs above:

| Run tag | Training data |
| --- | --- |
| `a4-d20-sft-compare-s42-original-plus-ultrachat` | The complete original mixture plus 190,447 UltraChat conversations x1 |
| `a4-d20-sft-compare-s42-original-plus-openmath-plus-ultrachat` | Original + OpenMath + UltraChat |

[UltraChat 200K](https://huggingface.co/datasets/HuggingFaceH4/ultrachat_200k) `train_sft` (MIT) is
multi-turn general chat generated by ChatGPT, a different source from SmolTalk's Magpie data.
`part2/ultrachat_data.py` prepares it like OpenMath: the Hub revision is pinned
(`8049631c405ae6576f93f445c6b8166f76f5505a`), and a conversation longer than 2,048 rendered tokens is
**skipped, not truncated**. Truncation would cut a reply mid-sentence and drop `<|assistant_end|>`.
Rows the renderer would reject (wrong role order, empty turn, ending on a user turn) are skipped too.

| UltraChat `train_sft` | Rows |
| --- | --- |
| Seen | 207,865 |
| Kept (at most 2,048 tokens) | 190,447 (91.6%) |
| Skipped, over 2,048 tokens | 17,387 (8.4%) |
| Skipped, empty turn | 31 |

The kept conversations hold 204,595,894 tokens (median 1,040). At the inherited 1,048,576 tokens per
optimizer step, UltraChat added 198 steps (467 -> 665, +42%), about 30% of the run's training tokens.
As with OpenMath, this compares data addition at the original one-epoch configuration, not matched
compute.

Results (all from D20 step 4,980; validation bpb on the unchanged original validation mixture; GSM8K on
the first 128 test questions, 0/128 before SFT in every run):

| Run | Rows | Steps | Final val bpb | GSM8K after SFT |
| --- | --- | --- | --- | --- |
| `...-original` | 789,759 | 467 | 0.2855 | 3/128 (2.3%) |
| `...-original-plus-openmath1m` | 1,778,621 | 925 | 0.2843 | 50/128 (39.1%) |
| `...-original-plus-ultrachat` | 980,206 | 665 | 0.2834 | 1/128 (0.8%) |
| `...-original-plus-openmath-plus-ultrachat` | 1,969,068 | 1,123 | 0.2818 | 40/128 (31.3%) |

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part2/modal_sft.py --mixture original-plus-ultrachat --tag a4-d20-sft-compare-s42-original-plus-ultrachat
# only after nanochat_cache/a4/ultrachat_200k-train_sft-ctx2048-v1/manifest.json exists:
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part2/modal_sft.py --mixture original-plus-openmath-plus-ultrachat --tag a4-d20-sft-compare-s42-original-plus-openmath-plus-ultrachat
```

Prepared data: `nanochat_cache/a4/ultrachat_200k-train_sft-ctx2048-v1/` (`train.parquet`,
`manifest.json`), shared by both UltraChat runs.

## Part Two evaluation

`part2/modal_eval.py` evaluates the pretrained baseline and the four SFT runs above in parallel, one
H100 each, with the same restored nanochat source. Each evaluation writes to a fresh
`nanochat_cache/a4/eval/<tag>/` folder; the training runs are only read.

| Model | Evaluations |
| --- | --- |
| Pretrained `a4-baseline-d20-s42-r2` (step 4,980) | CORE; ARC-Easy, ARC-Challenge, MMLU (multiple choice) |
| Each SFT run (its final step) | ARC-Easy, ARC-Challenge, MMLU, all 1,319 GSM8K, HumanEval, ChatCORE |

Generation uses chat_eval's defaults (greedy, 512 new tokens), as in the 128-question check. The
pretrained model is not scored on GSM8K or HumanEval: it does not use the chat format, and it already
scores 0/128 on GSM8K.

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run a4/part2/modal_eval.py --smoke    # 8 problems per task
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part2/modal_eval.py    # full evaluation
```

Results: `nanochat_cache/a4/eval/<tag>/results.json`, with `chat_eval.log`, `core.log` and `status.json`.
Pass `--tags a,b` to evaluate only some models.

## OpenMath SFT (Part Two additional-data experiment)

`part2/openmath_data.py` formats NVIDIA OpenMathInstruct-2 as user problem / assistant
`generated_solution\n#### expected_answer`. The selected split is the official
`train_1M` subset. Answers retain mathematical expressions; this is a format
conversion, not a conversion of every MATH answer to a GSM8K numeric answer.
Dataset attribution and license: [NVIDIA OpenMathInstruct-2, CC BY 4.0](https://huggingface.co/datasets/nvidia/OpenMathInstruct-2).

This dataset supplies worked GSM8K and MATH solutions and augmented problems,
making it relevant to the later GSM8K RL task. Its expected-answer field gives
us a consistent final-answer target. For augmented problems these targets are
majority-vote answers, so the conversion preserves the source labels rather
than claiming independent correctness verification.

Submitted application: [OpenMath SFT on Modal](https://modal.com/apps/alessiacodes/main/ap-zjNxkL3zPTPi3ijtN4MGOG).
[W&B full run](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/a4-d20-openmath1m-sft-s42-r2).
The replacement pipeline completed **457 optimizer steps**. Final validation bpb
was **0.1840** (initial 0.5953), and GSM8K accuracy on the fixed 128-question
sample improved from **0/128 to 47/128 (36.72%)**. The model, optimizer and
metadata at step 457 were verified in persistent storage. The first attempt failed during
CPU preparation because Python 3.10 lacks `hashlib.file_digest`; the replacement
uses a tested incremental SHA-256 implementation and reused cached downloads.

The module pins the dataset revision and records hashes and filtering counts.
Repeated normalized problems share a deterministic split (approximately 1% held
out), and complete conversations longer than 2,048 tokens are discarded so the
final answer and end token survive. The train split is shuffled with seed 42.
Examples with empty fields or ambiguous `####` delimiters are rejected.
Prepared counts: **988,862 train / 9,684 validation**, with 750 invalid rows and
704 over-context examples removed. Complete train conversations contain
470,896,024 tokens before best-fit packing/padding. Dataset revision:
`469216e3f46f4dacf476b382e192485ea51a143e`.

```powershell
a4/.venv/Scripts/python.exe -m unittest discover -s a4/tests -t . -p test_openmath_data.py -v
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part2/modal_sft.py --tag a4-d20-openmath1m-sft-s42-r2
```

The detached pipeline prepares data on CPU, passes a four-optimizer-step H100
smoke test, then runs a full epoch from **D20 pretraining step 4,980**. It restores
the nanochat source archived by pretraining and applies a recorded, targeted SFT
adapter. It inherits the pretrained batch sizes and learning rates and retains
the upstream optimizer warm start, LR schedule, assistant-only loss and packing.
Evaluation uses 524,288 held-out OpenMath tokens every 200 steps, replacing the
original much larger validation budget and ChatCORE suite. The first 128 GSM8K
test problems are evaluated before and after SFT with the same greedy 512-token
generation settings. These are preliminary comparisons, not full-test scores.
The original-data SFT comparison is described above. Midtraining remains a
separate experiment.

Persistent paths in `nanochat-vol`:

```text
nanochat_cache/a4/openmath-train_1M-gsm8k-v1/
  train.parquet, val.parquet, manifest.json
nanochat_cache/a4/a4-d20-openmath1m-sft-s42-r2/
  chatsft_checkpoints/a4-d20-openmath1m-sft-s42-r2/
    model_NNNNNN.pt, optim_NNNNNN_rank0.pt, meta_NNNNNN.json
  tokenizer/
  manifest.json, status.json, wandb.json
  prepare.log, sft.log, chat_sft_adapted.py
  gsm8k_before.json, gsm8k_after.json
  pretrain_source.zip, modal_sft.py, openmath_data.py
```

Checkpoints are committed every 250 optimizer steps and at the end. The base
checkpoint is linked for loading and remains in its original directory. SFT
outputs use the new run tag. These checkpoints can initialize RL; the current
SFT script does not implement exact interruption/resume of its data iterator.
Use `status.json` for the final step and completion state. A final model checkpoint
is saved before the after-training GSM8K evaluation; `completed` means both
training and evaluation succeeded. W&B contains metrics; model weights stay in
the Modal volume. The GPU job timeout is 12 hours, not a spend cap.

For later RL/evaluation, set:

```bash
export NANOCHAT_BASE_DIR=/vol/nanochat_cache/a4/a4-d20-openmath1m-sft-s42-r2
uv run python -m scripts.chat_rl --model-tag=a4-d20-openmath1m-sft-s42-r2 --model-step=FINAL_SFT_STEP --run=YOUR_RL_RUN
```

Current d20 launch: [Modal application](https://modal.com/apps/alessiacodes/main/ap-hmzf2pA451LiJ19GaDjMTe),
[W&B run](https://app.forge.coreweave.com/alessia-ruberto04-university-of-toronto/nanochat-a4/runs/a4-baseline-d20-s42-r2).
The d20 replacement completed 4,980 steps (5,221,908,480 tokens), with final
validation loss 0.740097 bits per byte. The final model, optimizer and metadata
at step 4,980 were verified in persistent storage.
The previous d12 app has stopped, and its checkpoints remain under its original tag.
Check `status.json` for completion and `pretrain.log` for progress.

Run from the repository root, using the existing Modal profile and
`nanochat-secrets` secret (containing `WANDB_API_KEY`):

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part1/modal_pretrain.py --tag a4-baseline-d20-s42-r2
```

The remote pipeline checks the cached A3 dataset and tokenizer, runs a four-step
smoke test under `a4-baseline-d20-s42-r2-smoke-TIMESTAMP`, and starts full pretraining under
`a4-baseline-d20-s42-r2` only if that succeeds. It refuses to overwrite existing run
directories. To launch another fresh attempt, pass a new `--tag`. For only the
smoke test, pass `--smoke-only` with a fresh tag. Full training has a twelve-hour
timeout; it is not a dollar budget.

## Saving and continuing

Persistent Modal Volume: `nanochat-vol`. Each run is stored at:

```text
nanochat_cache/a4/a4-baseline-d20-s42-r2/
  base_checkpoints/a4-baseline-d20-s42-r2/
    model_NNNNNN.pt
    optim_NNNNNN_rank0.pt
    meta_NNNNNN.json
  tokenizer/tokenizer.pkl
  tokenizer/token_bytes.pt
  source.zip
  manifest.json
  wandb.json
  status.json
  pretrain.log
```

Checkpoints are saved every 250 steps and at the final step, with an explicit
Volume commit after each save. We retain intermediate checkpoints, too.
Metadata includes model configuration, training arguments, data-loader position,
and loop state. `manifest.json` records source and tokenizer hashes. `source.zip`
contains the exact nanochat source and A4 runner used by that launch.

W&B records training and validation curves and run configuration; `wandb.json`
contains its URL. **The weights live in Modal, and are not uploaded as W&B
Artifacts.** Keep a second copy of the completed run locally:

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal volume get nanochat-vol nanochat_cache/a4/a4-baseline-d20-s42-r2 ./a4/outputs/a4-baseline-d20-s42-r2
```

The cached dataset is a symlink to the existing A3 data, so it is not a
self-contained dataset backup. The tokenizer and source are independent copies.
Generated `outputs/` files are ignored by Git; do not commit model binaries.

Resume interrupted pretraining from a **complete** checkpoint, for example:

```powershell
a4/.venv/Scripts/python.exe -X utf8 -m modal run --detach a4/part1/modal_pretrain.py --tag a4-baseline-d20-s42-r2 --resume-step 250
```

This retains the original training horizon and resumes W&B using the same run ID.
Use the original source and tokenizer when resuming. The runner is intentionally
single-GPU so the optimizer always has the same rank layout. Resume is not a way
to extend an already finished training schedule.

For later SFT/evaluation jobs, mount `nanochat-vol` at `/vol` and set:

```bash
export NANOCHAT_BASE_DIR=/vol/nanochat_cache/a4/a4-baseline-d20-s42-r2
```

Load `--model-tag=a4-baseline-d20-s42-r2` and explicitly pin the final `--model-step`
for reproducible comparisons. In the saved nanochat environment, the existing
SFT script can then load this base checkpoint:

```bash
uv run python -m scripts.chat_sft --model-tag=a4-baseline-d20-s42-r2 --model-step=FINAL_STEP --run=a4-baseline-sft
```

The SFT script writes a separate `chatsft_checkpoints/` directory. Keep the base
checkpoint unchanged so all later experiments can start from the same weights.
Preserve the optimizer: the current SFT script warm-starts it by default.

A4 asks for both SFT and midtraining. This A3 nanochat revision has `chat_sft.py`
and `chat_rl.py` but no separate midtraining script. Midtraining still needs a
separate implementation or a deliberate version choice; `modal_sft.py` implements
only the additional-data SFT experiment.

The runner defaults to d20. Pass `--depth 12` and the original tag when resuming a d12 checkpoint. D20 starts from scratch; d12 weights cannot be resumed into a different architecture.


Restart r2 submits the remote pipeline with spawn and exits the local entrypoint. The detached app owns the pipeline independently of the submitting terminal. The first d20 attempt was cancelled before step 250; r2 starts from scratch.


