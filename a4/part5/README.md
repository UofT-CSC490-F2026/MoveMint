# Part Five: on-policy distillation (SDPO and external D32 teacher)

Moved from `a4/README.md`. Run commands from the repository root.

## Successful-peer SDPO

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
[the experiment plan and literature](external_plan.md).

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

The Part Five draft is [report/part5.tex](../report/part5.tex), included by
[report/a4.tex](../report/a4.tex). Build with
`latexmk -pdf -interaction=nonstopmode -halt-on-error -outdir=build a4.tex`
from `a4/report`. Pending test scores and the separate RL comparison are
explicitly identified in the draft.

### Pure-SDPO stability pilots

The initial failure is followed by four bounded, **pure-distillation** pilots
(`rl_weight=0` in every variant). Correctness selects successful peer solutions;
it is not an additional reward-gradient objective. The
[pilot plan](pilot_plan.md) was committed as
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
See [the investigation](investigation.md) for output analysis, exact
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
