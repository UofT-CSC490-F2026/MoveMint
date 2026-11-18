# CLAUDE.md — CSC490 A4: RL-ing nanochat (whole assignment, team playbook)

Shared context for every teammate's Claude session. Role-specific instructions are in
`agents/` next to this file. To make them Claude Code subagents, copy them into `.claude/agents/`:
`mkdir -p .claude/agents && cp agents/*.md .claude/agents/` (run in `a4/part3`, or into the repo root's `.claude/agents/`).

| Role (agent file) | Owns | Never does |
|---|---|---|
| `rl-engineer` | code changes, data conversion, smoke tests, Modal launches, `RUNS.md` ledger | write report prose, pick rewards without analyst input |
| `analyst` | logs → stats, error categories, EDA, figures, tables (`a4/analysis/`) | launch GPU jobs, change training code |
| `writer` | `A4.pdf` text, literature, Part 1, captions, hypotheses wording | invent or round numbers not in `RUNS.md` / analysis outputs |
| `reviewer` | independent pre-submission audit (rubric, stats, code, claims) | edit the work it is reviewing |

**Who owns what:** Parts **3 and 4** are owned by karkabbage + Erin (erinkim16), on branch `a4-p3`
(Erin's original work: `a4-part3-4`). Parts **2 and 5** are owned by the other teammates (branch `a4-part2-and-5`).
The roles below are hats, not people: either Part 3/4 owner can be engineer or analyst in a given session.

At session start, if the user hasn't said which role they're in, ask once, then follow that
role's file in `agents/`. Launch Claude from this folder (`a4/part3`) so it finds `.claude/agents/`,
or copy the files to the repo root's `.claude/agents/`.

The previous version of this file is `CLAUDE.prev.md`.

---

## 1. Assignment at a glance (due **Fri Nov 20, 10:59pm**)

Deliverable: `a4/A4.pdf` (names + student IDs on page 1) on branch **`a4`**, PR to the course
repo, and on Quercus. We currently work on `a4-p3`; merge into `a4` before the PR.

| Part | Marks | What's asked | Main outputs |
|---|---|---|---|
| 1 GRPO review | 5 | 1 paragraph: nanochat RL vs GRPO, and why | component table + paragraph |
| 2 SFT & midtraining | 15 | run SFT (midtraining is merged into it), compare to pretrained; add datasets, rerun with the same config, compare | W&B runs, ChatCORE table, dataset justification |
| 3 Replicate RL | 30 | replicate Karpathy's GSM8K RL run; reward/eval curves vs original; cluster correct/incorrect problems + EDA | overlay plots, error taxonomy, EDA figures |
| 4 Complex rewards | 30 | ≥2 new rewards grounded in Part 3; combined run; each reward in its own environment; compare mistakes; summary table | runs, transition plots, summary table |
| 5 On-policy distillation | 20 | pick OPD/SDPO method, **commit hypothesis before running**, run, ablate, compare to RL | hypothesis commit, runs, comparison |

What can start now vs. what has to wait:

| Part | Start now | Has to wait for |
|---|---|---|
| 1 GRPO review | read the implementation, write the comparison | nothing |
| 2 SFT | baseline SFT is done; find, justify and format the extra datasets | each run needs its starting checkpoint. The extra-data runs can go side by side once inputs and compute are ready |
| 3 Baseline RL | smoke test, reward/eval plots, per-question logging | the SFT checkpoint (done). Mistake categories can start as soon as rollouts exist |
| 4 New rewards | reward hooks; code to compare mistake categories across runs | Part 3's observed failures to choose the rewards. After that, the combined and single-reward runs go in parallel from the same SFT |
| 5 On-policy distillation | pick the method, implement it, **commit the hypothesis** | the student is the selected Part 2 checkpoint; the teacher is the Part 3 baseline RL checkpoint. Can run alongside Part 4. The final comparison needs the RL results |

Graded on: **understanding of the literature**, **ablation quality and tracking**, **code quality**.

Watch out:
- **`A4.pdf` vs `a4.pdf` on macOS.** `a4/a4.pdf` is the assignment handout, and macOS filenames
  are case-insensitive, so writing `a4/A4.pdf` overwrites it. Move the handout first
  (e.g. `a4/handout/a4-handout.pdf`).
- **`a4/part3/transfer.zip` (2.3 GB) and `a4/part3/transfer/`** are now in `.gitignore`. Never force-add them;
  GitHub rejects files over 100 MB.

## 2. Pipeline and storage

```
base_train -> chat_sft (SFT + old midtraining; mid_train.py removed upstream in 1ddaad1, Jan 31 2026) -> chat_rl
```
- Source: `a3/nanochat` (A3 fork). Runs go through **`a4/part3/modal_rl.py`** on Modal: smoke tests on
  1×L4, full runs on **8×H100 with `torchrun`**, like Karpathy's original. No local GPU.
- `chat_rl.py` loads the **SFT** checkpoint. RL only works if SFT already taught the chat format,
  calculator tool calls (`<|python_start|>…<|output_end|>`) and the `#### <answer>` ending.
- Modal volume `nanochat-vol`:
  - pretraining: `nanochat_cache/a4/a4-baseline-d20-s42-r2/base_checkpoints/…` (final step 4980; see `a4/README.md`)
  - **Part 3 SFT start point**: `nanochat_cache/a4/a4-d20-sft-compare-s42-original/chatsft_checkpoints/a4-d20-sft-compare-s42-original/model_000467.pt`
    (default "original" mixture; `manifest.json`/`status.json` next to it). Team GSM8K on the first 128 test
    questions: 0.0% before SFT → 2.3% after (noisy; the full greedy eval is still to do).
  - each RL run, inside the same base dir: `chatrl_checkpoints/<run>/` (weights) and
    `chatrl_logs/<run>/` (`rollouts_rank*.jsonl`, `eval_rank*.jsonl`, `config.json`, `rl.log`, `eval_*.log`,
    `status.json`, W&B files)
- RL algorithm (`scripts/chat_rl.py` docstring): on-policy REINFORCE-style "GRPO". No KL, no PPO
  ratio/clip, DAPO token-level normalization, advantage = r − mean(r) over 16 samples.
  Reward = `--reward` from the registry in `tasks/gsm8k_rewards.py` (default `correct` = upstream's
  0/1 string match, unchanged).
- LR schedule `lrm = 1 − step/num_steps`, checkpoints every 60 steps, pass@k eval every 60 steps
  on 400 test problems at **temperature 1.0**.

## 3. Reference ("original") run — Part 3 target

From Karpathy's nanochat walkthrough (discussion #1), shown on **Lecture 8 slide 38**
("Post-training GPT (RL)"), W&B run `d20speed`, default settings, **~1.5 h on 8×H100**.
Values read off the screenshot are approximate:

| In-training metric (400 test problems, temp 1.0) | Start | End |
|---|---|---|
| reward (training rollouts) | ~0.02 | ~0.06, noisy, ~467 steps |
| pass@1 | ~2.2% | ~6.2% (around step 420) |
| pass@8 | ~15% | ~21%, bumpy |

- Report card (old README), greedy `chat_eval` on the full test set: **MID 2.50% → SFT 4.55% → RL 7.58%**.
  This is a *different metric* from the in-training pass@1. Compare our in-training curves to his
  curves, and our final `chat_eval` to 7.58%.
- His pass@8 chart's x-axis is **wall-clock minutes**, not steps. Convert before overlaying.
- It's a screenshot, so digitize it (WebPlotDigitizer) and say in the report that values are read off the chart.
- His own claims to test or discuss: "pass@8 >> pass@1 → gap to be claimed with more RL and more
  epochs"; improvements larger on bigger models (d30); RL "creates a GSM-specific model, not a
  general chat model" (→ measure forgetting).
- Our SFT starting point differs: d20 on **ClimbMix** (not FineWeb-EDU), **12:1** tokens:params
  (original ~20:1), FP8, merged SFT. So compare the **SFT→RL gain**, not just absolute numbers.

## 4. Budget — $500 Modal credits; target ≤ $250 total, hard cap $300

Modal H100 ≈ **$3.95/h** (per-second billing) plus small CPU/RAM charges, so plan with **~$4.10 per H100-hour**.
Estimate: Karpathy's run took ~1.5 h on 8×H100 ≈ 12 H100-hours. Our full runs also use 8×H100, so a
full 467-step run is **~1.5–2 h wall-clock ≈ 12–16 H100-h ≈ $50–65** (GPU-hours, and so cost, would be about
the same on 1 GPU, just 8× slower). The L4 smoke test does not give H100 timing: **recalibrate from the
first real run's `rl.log` / `status.json` `elapsed_seconds`**:
`cost ≈ elapsed_hours × 8 GPUs × 4.10`.

Core plan (estimates; the engineer updates them in `RUNS.md` after the smoke test):

| Item | Runs | Est. $ |
|---|---|---|
| Pretraining d20 (already launched; check Modal dashboard for actual) | 1 | ~40 |
| SFT baseline + full eval | 1 | ~12 |
| Part 2: one extra-data SFT run + eval | 1 | ~15 |
| RL smoke tests + timing | 2–3 | ~6 |
| Part 3: `rl-baseline`, full 467 steps | 1 | ~45 |
| Part 4: 3 runs (combined + 2 single-reward) **stopped at step 240** | 3 | ~70 |
| Part 5: OPD main to step 240 + 2 short ablations (~120 steps) | 3 | ~55 |
| Final evals, batched (GSM8K full + guardrail tasks + OOD slice) | — | ~12 |
| **Core total** | | **~255** |

Stretch, only if the ledger allows, in priority order (each needs team OK if the total would pass $250):
1. `rl-combined` run to the full 467 steps instead of 240 (+~$23). Decide **before** launching: killed runs can't resume, because chat_rl saves no optimizer state.
2. Off-policy distillation baseline for Part 5 (rejection-sampled teacher data → short SFT) (+~$10).
3. Second Part 2 dataset (+~$15).
4. Repeat `rl-baseline` with another seed to step 240, to measure seed variance (+~$23).

**Matched-step truncation is fair** only with **`--stop-step 240`**, which keeps `num_steps` = 467.
(`--num-steps 240` would shrink the LR schedule and break the comparison; it is for smoke tests only.) The LR
schedule depends only on `num_steps`, which is unchanged. So a full-config run stopped at step 240 follows exactly the same schedule as the
baseline up to that point. Compare it with the baseline's **step-240 checkpoint**, and say so in the report.

Cost rules:
- Kill a run at the step-60 eval if it is clearly broken: NaN/inf loss, `sequence_length` collapsing to
  ~1 token or pinned at 256, pass@1 far below SFT.
- Smoke tests check correctness; only one short H100 smoke is needed for timing.
- Analysis, plots and stats run locally on CPU. **Never** on a Modal GPU.
- Use `--detach` for long runs; `timeout` is already set in `a4/part3/modal_rl.py`.
- Log every launch in `RUNS.md` (H100-hours and $) the same day, from Modal's usage page.

## 5. Global rules (all roles)

- **Never launch a paid Modal run without the user's explicit OK.** Smoke-test first.
- Don't change `chat_rl.py` default hyperparameters. Every ablation changes exactly one thing.
- Keep `--device-batch-size` fixed (8) for every real RL run (the L4 smoke uses 4; that's fine). The loss is normalized per pass of
  `device_batch_size` sequences, and in-training pass@k uses k = device_batch_size, so changing it
  changes both the gradient and the metric.
- Never train on the GSM8K **test** split. Check every added dataset for test overlap.
- Unique `--run` name per run (the runner refuses to reuse one); pin `--sft-step 467`; commit before full
  runs (`modal_rl.py` refuses uncommitted `a3/nanochat` changes and records the commit hash in W&B + `status.json`).
- A4 code changes live in `a3/nanochat` (`scripts/chat_rl.py`, `tasks/gsm8k_rewards.py`), **behind flags whose
  defaults reproduce upstream exactly** (`--reward correct`, `--seed 0`, `--stop-step -1`). Keep it that way;
  the team agreed to edit `a3/nanochat` for A4.
- **Single sources of truth:**
  - `RUNS.md`: runs, status, cost, W&B links, final evals
  - `HYPOTHESES.md`: hypotheses, committed before the runs they predict
  - `a4/analysis/out/`: every number in the report
- Large files (rollout logs, checkpoints, zips) stay off git: volume + `a4/outputs/` + W&B artifacts.
- W&B project `nanochat-a4`. Group names: `part2`, `part3`, `part4`, `part5`, `*-smoke`.
  For now each person logs to their own entity on the CoreWeave W&B server (e.g. `limkar-university-of-toronto`); merge into the team entity later (§9).

## 6. Evaluation protocol (decided up front; all parts)

| Tier | Metric | Where |
|---|---|---|
| Primary | GSM8K pass@1, **greedy, full 1319-problem test set**, saved **per problem** | automatic at the end of each run (`eval_rl.log`), or `modal_rl.py --eval-only rl --run R --eval-step N` |
| Diagnostic | in-training pass@1/pass@8 (400 problems, temp 1.0), reward, `correct_rate`, length, format rate, % truncated, % zero-variance groups, error-category mix | W&B + rollout logs |
| Guardrail | ARC-E/C, MMLU, HumanEval via `chat_eval -i rl` **without `-a`** → forgetting table | final evals |
| OOD | small slice (~300) of SVAMP or GSM-Plus / GSM-Symbolic: do gains transfer or are they memorized? | final evals |
| Qualitative | 5–10 fixed prompts (GSM + general chat) answered by every checkpoint, shown side by side | report appendix |

Statistics (Anthropic, "A statistical approach to model evals"; Miller 2024):
- SE = √(p(1−p)/n) and a 95% CI on every reported accuracy.
- Compare models with **paired** tests on the same problems (paired bootstrap or McNemar), reporting
  the mean difference, CI and correlation.
- State the minimum detectable effect for n = 1319 (roughly 2–3 points at our accuracy). Smaller differences are "not distinguishable".
- In-training eval noise, measured on our baseline (FINDINGS.md §7): the logged pass@1 (1 sample, 400 problems) has a paired SE of
  ~1.7 points between two checkpoints (95% CI ±3.3, minimum detectable effect ~4.7). Per-problem accuracy over all 8 samples, paired,
  has SE ~0.7 (CI ±1.4, MDE ~2). **Compare Part 4/5 runs with the 8-sample paired metric.** One seed per run, so seed variance is
  not included in these numbers. Say so. Don't over-read wiggles.
- The grader compares strings after removing commas, so `10.00` ≠ `10`. Measure how many verdicts it gets wrong in each direction (Zhu et al. 2025: grader flaws can skew scores by up to 100% relative).

## 7. Part-by-part plan (steps · outputs · skills · keep in mind)

### Part 1 — GRPO review (writer; ~half a day; $0)
Steps:
1. Build a component table: reward (reward model → rule-based), advantage (value model + GAE → group mean/std → group mean),
   trust region (clip + KL → none), length normalization (1/|o| → token-level per micro-batch). Columns: PPO / GRPO / nanochat.
2. One paragraph on *why*:
   - the run is short and single-step on-policy, so the ratio is always 1;
   - one GPU, so no reference model;
   - Dr. GRPO's length and difficulty biases;
   - DAPO's token-level loss.
3. Mention what's missing: no zero-variance filtering (DAPO dynamic sampling), no entropy/KL monitoring.

Outputs: table + paragraph.
Skills: reading RL papers, PPO/GRPO math.
Readings: Schulman 2017 (PPO); Shao 2024 (DeepSeekMath, **arXiv:2402.03300** — the handout's citation is wrong); DAPO; Dr. GRPO; Ranzato 2015; Ziegler 2019; Lecture 8 slides 9–12.

### Part 2 — SFT & midtraining (Alessia + Em; branch `a4-part2-and-5`; ~$27)
**Team plan:**
1. Wait for the baseline SFT. Done: `a4-d20-sft-compare-s42-original`, step 467.
2. Two extra-data SFT runs, same config, only the data changes:
   - **+math** (Alessia);
   - **+conversation** (Em).
   For both, check the format matches: conversations must fit in the sequence length (2048), and math
   must match the GSM8K format (`explanation #### <answer>`).
3. When both are done, one run with **math + conversation together**. The branch already has
   UltraChat mixtures (`original+ultrachat`, `original+openmath+ultrachat`; commit `cc4b8fe`).
4. Report (karkabbage writes this point): midtraining was merged into `chat_sft` upstream (commit 1ddaad1,
   Jan 31 2026). It is "not as needed now that we have a BOS-aligned dataloader", so one `chat_sft` run
   covers both stages.

**Candidate datasets:**

| Type | Dataset | Notes / issues |
|---|---|---|
| Conversation | [HuggingFaceH4/ultrachat_200k](https://huggingface.co/datasets/HuggingFaceH4/ultrachat_200k) | big; answers are too long for nanochat → filter by length |
| Conversation | [Magpie-Align/Magpie-Llama-3.1-Pro-300K-Filtered](https://huggingface.co/datasets/Magpie-Align/Magpie-Llama-3.1-Pro-300K-Filtered) | issues: TBD |
| Conversation | [HuggingFaceH4/no_robots](https://huggingface.co/datasets/HuggingFaceH4/no_robots) | small, human-written |
| Math | [microsoft/orca-math-word-problems-200k](https://huggingface.co/datasets/microsoft/orca-math-word-problems-200k) | verbose; doesn't match the GSM8K output format |
| Math | [nvidia/OpenMathInstruct-2](https://huggingface.co/datasets/nvidia/OpenMathInstruct-2) | very big. **Recommended:** filter to `augmented_gsm8k`, use `split='train_1M', streaming=True`, sample 50–100K, convert to `explanation #### answer` |
| Math | [codelion/gsm8k-synth](https://huggingface.co/datasets/codelion/gsm8k-synth) | already GSM8K-style (verbose answer, then `#### 4`) |

**Watch out:**
- **Test contamination.** `gsm8k-synth` and OpenMathInstruct-2 `augmented_gsm8k` are derived from GSM8K.
  Run an n-gram overlap check against the GSM8K **test** set and drop any matches.
- **Calculator format.** GSM8K's `<<expr=result>>` annotations become calculator tool calls in
  `tasks/gsm8k.py`. Math data without them teaches mental arithmetic, which a d20 model is bad at.
  Convert computable steps where possible, or say in the report that the data has no tool calls.
- Check whether nanochat's SmolTalk copy already contains the conversation data.
- Steps/tokens confound: more data means more SFT steps. Either match steps or report against tokens seen.

**General steps:**
1. Run SFT from the final pretrain step with default config (midtraining is merged into `chat_sft`; say so, citing commit 1ddaad1). Log to W&B `part2`.
2. Evaluate the pretrained model (CORE / BPB via `base_eval`) and the SFT model (full ChatCORE suite + GSM8K full test). Record **SFT pass@16** too: it predicts how much RL can gain.
3. Choose an additional dataset, justified by SmolLM2 (math data such as MetaMathQA / NuminaMath-CoT improved math benchmarks). Before adding it:
   - check whether nanochat's SmolTalk copy already contains that data;
   - convert it to nanochat's calculator tool-call format where possible (unconverted data teaches mental arithmetic, which a d20 model is bad at);
   - run an n-gram overlap check against the GSM8K test set.
4. Rerun SFT with the same config and only the data changed. Note the step/token confound: either match steps or report against tokens seen.
5. Compare: GSM8K + ChatCORE (forgetting?), loss curves, pass@16.

Optional data idea (DeepSeek-R1 stage 2, Lecture 8 slide 24): rejection-sampled self-generated GSM8K-train solutions (keep only correct ones). They come in nanochat's format already.
Skills: HF `datasets`, data cleaning/format conversion, nanochat `Task`/`TaskMixture`, Modal.

### Part 3 — Replicate RL + error analysis (engineer then analyst; ~$51)
Engineer steps:
1. Code changes in §8.
2. Smoke test (correctness) and timing (sec/step) → update the cost table in `RUNS.md`.
3. Launch `rl-baseline` full (467 steps) **as early as possible**: everything downstream depends on it.
4. Final greedy eval of step 240 and the final checkpoint.

Analyst steps:
1. Digitize Karpathy's curves and overlay them on ours. Convert his pass@8 x-axis from minutes to steps.
2. Write up differences and their causes:
   - pretraining data and token ratio;
   - merged SFT;
   - hardware: we also use 8×H100, so rank sharding matches; FP8 pretraining;
   - seed;
   - eval noise.
3. Error taxonomy with the rule-based categorizer (`error_category` in `a4/part3/analyze_rl.py`; it already has
   sign / scale / stopped-at-intermediate / copied-a-number / close categories). Category labels are justified as **operational definitions** (rule + examples + related literature classes, `FINDINGS.md` §2). Hand labeling is **not required**. Optional extra evidence: an agent labels `figures/label_sample_<run>.csv`, a person spot-checks ~20, and the report gives agreement. Must cover:
   - format failure (no `####`);
   - truncated (hit 256 tokens);
   - string mismatch (numerically equal);
   - arithmetic / tool misuse;
   - wrong setup / reasoning.
4. Clustering: embed wrong answers or questions (e5-small / EmbeddingGemma, from the course's contrastive-learning lecture) → k-means + UMAP → name the clusters from their top terms/examples. Optional: LLM-as-judge labels with a human spot check (Zheng et al. 2023).
5. EDA:
   - accuracy vs difficulty (number of `<<…>>` steps in the reference, question length);
   - per-problem solve-rate histogram (0/16, mixed, 16/16) early vs late;
   - category share over steps;
   - length vs correctness;
   - which problems go from 0/16 to solved.
6. Key structural analyses:
   - **% zero-variance groups over training.** All-0 groups give no gradient, so most compute is wasted at ~5% accuracy. This motivates Part 4.
   - **pass@1 vs pass@8**: does RL sharpen answers the model can already produce, or expand what it can solve?
   - **Response length of wrong answers over time** (Dr. GRPO's length bias).
   - **Generation vs training time split** (why 1-GPU RL is slow; PipelineRL / AReaL).
7. Save category counts. They justify the Part 4 rewards.

Skills: pandas, matplotlib, sklearn, sentence-transformers, stats, W&B API.
Readings: Cobbe 2021, DAPO, Dr. GRPO, ScaleRL (zero-variance filtering), PipelineRL, AReaL.

### Part 4 — Complex rewards / environments (engineer implements, analyst compares; ~$70)
Steps:
**Chosen 2026-11-13** (evidence in `FINDINGS.md`, predictions in `HYPOTHESES.md` H4.1–H4.3):
`format` (aborts without `####` grew from 20% to 37% of wrong samples), `process` (49% of groups are all-wrong;
"wrong setup" is 42% of errors) and `combined`, in `gsm8k_rewards.py`. Runs: `a4-rl-{format,process,combined}`,
`--stop-step 240 --group part4`, vs `a4-rl-baseline-r2` at step 240.
1. Choose ≥2 rewards, each tied to a Part 3 category with counts. Candidates:
   - **format**: small bonus for a well-formed `#### <number>`;
   - **process**: fraction of the reference's intermediate `<<expr=result>>` values found in the model's calculator outputs;
   - **truncation penalty**: DAPO-style overlong shaping;
   - **numeric correctness**: compare as floats.
2. Optional extra "environments" (Lecture 8: "What RL data would you add to nanochat?"; Qwen3.5 environment-scaling slide):
   - difficulty-filtered GSM8K that drops problems the SFT model solves 0/16 or 16/16 (DAPO dynamic sampling / ScaleRL);
   - GSM8K-socratic;
   - MetaMathQA GSM rephrasings (train only; check test overlap).
3. Implement each as an entry in `REWARDS` in `a3/nanochat/tasks/gsm8k_rewards.py` (returns a dict of components;
   the sum is the reward; every component is logged per rollout). Select with `--reward <name>`. Add unit tests to
   `a3/nanochat/tests/test_gsm8k_rewards.py`, including hacking attempts.
4. Keep correctness dominant (e.g. `correct + 0.1·format + 0.2·process`). With r − mean and no std, **reward scale acts like a learning rate**; note it, and add a weight sweep only if budget allows.
5. Runs: #1 = `rl-baseline` (Part 3); #2 = `rl-combined`; #3+ = `rl-<reward>`, each reward alone with correctness. Same config, seed and SFT step; stop at step 240 unless the stretch plan applies. Record this reading of the handout's ambiguous wording in the report.
6. Compare on `correct_rate` and greedy full-test accuracy (paired vs baseline at the matched step), **never on total reward**.
7. Check whether shaped rewards **revive zero-variance groups** (all-wrong groups get gradient again). This is the likely mechanism if they help.
8. Reward-hacking audit (Lecture 8 slides 13–15): format/process reward rising while correctness is flat? Show 2–3 example outputs that game the reward.
9. Mistake comparison: per-problem category transition matrix (baseline → new run), stacked bars, the same problem's output across runs.
10. Summary table: run, rewards, steps, GSM8K pass@1 ± CI, paired Δ vs baseline, pass@8, length, % truncated, % no `####`, % zero-var groups, OOD, guardrail Δ, $ cost, comment.

Expectations to cite: DeepSeek-R1 used rule-based accuracy + format rewards and avoided neural reward models because of reward hacking. Format rewards saturate within ~60 steps (Open-Reasoner-Zero). Complex shaping often adds ≤1 point (VERIFY-RL). **A well-explained negative result scores fine.**
Skills: Python reward functions + pytest, RL credit assignment, error analysis.

### Part 5 — On-policy distillation (engineer implements, writer writes hypothesis, analyst compares; ~$55)
Constraint: per-token distillation needs the **same tokenizer**, so no Qwen/Llama teachers. Options:
- **A (default):** teacher = best RL checkpoint (Part 3/4), student = SFT model. Per-token advantage = −(log p_student − log p_teacher) on sampled tokens, discount 0 (Thinking Machines OPD). Directly answers "OPD vs RL": does it reach RL's accuracy in fewer GPU-hours? (The blog claims 9–30× less compute.)
- **B: SDPO.** Self-teacher = the same model conditioned on the reference solution (or a correct sibling rollout); stop-grad on the teacher. Prediction: weak at d20, since SDPO gains increase with scale.
- **C (ambitious):** MOPD-style. Distill the Part 4 reward-specialist runs into one student; same-origin teachers are critical for stability, and ours all share one SFT checkpoint.

Steps:
1. Writer drafts the hypothesis in `HYPOTHESES.md`; **commit and push before any Part 5 launch**. The commit timestamp is the evidence.
2. Implement and test.
3. Main run to step 240 (OPD typically moves fast).
4. 2 short ablations (~120 steps). Choose from:
   - teacher (baseline RL vs combined RL);
   - reverse vs forward KL / JSD;
   - sampled-token vs top-k;
   - SDPO feedback type;
   - mixing in the GRPO advantage.
5. Stretch: off-policy distillation baseline (SFT on the teacher's correct samples). This is Lecture 8's on- vs off-policy comparison.
6. Compare with RL at equal GPU-hours: accuracy vs $ curve, error mix, forgetting.

Skills: PyTorch log-prob plumbing, KL estimators, careful tensor alignment for teacher contexts.

## 8. Code changes (engineer; see `agents/rl-engineer.md`)

Done (teammate's commit `8fe4e57` + merge on `a4-p3`):
- [x] Rollout JSONL `chatrl_logs/<run>/rollouts_rank{r}.jsonl`: `step, rank, example_idx, sample_idx, reward,
      components, correct, advantage, pred, ref, has_marker, num_tool_calls, num_tokens, truncated, response`
      (questions are joined back by `example_idx` in `analyze_rl.py`, same seed-42 shuffle).
- [x] Eval JSONL `eval_rank{r}.jsonl` (every sample of every in-training eval, with pred/ref/response).
- [x] W&B per step: `train_accuracy` (= correct_rate), `frac_zero_signal_groups`, `frac_truncated`,
      `frac_no_answer`, `tool_calls_per_sample`.
- [x] `--reward` registry, `--output-tag`, `--log-tag`, `--num-steps` (smoke only), `--wandb-project`.
- [x] `--seed` (0 = upstream seeds exactly), `--stop-step` (keeps the LR schedule), `--wandb-group`,
      `define_metric("step")`, git commit in W&B config + `status.json`, `elapsed_seconds`.
- [x] Runner: `--stop-step`, `--group`, `--eval-only rl|sft --eval-step N`, `--check-wandb`, refuses dirty full runs.
- [x] `analyze_rl.py`: numerically-equal answers (`10.00` vs `10`) were labelled "sign error"; now
      "format mismatch (numerically equal)".

To do:
- [ ] Error categories for arithmetic / tool misuse (bad calculator expression, ignored tool output).
- [ ] W&B: reward components per step, `gen_seconds` / `train_seconds`, a `wandb.Table` of ~20 rollouts every
      60 steps, JSONL uploaded as an artifact at the end.
- [ ] `--eval-only` for all tasks (guardrail) and an OOD slice.
- [ ] Part 4 reward entries + tests; Part 5 `--distill …`.
- [ ] Optional: an `H100:2` smoke to exercise the multi-GPU all-reduce paths before the first 8-GPU run.

## 9. Setup (once per person)

- **Modal (own workspace; the team workspace is capped at 3 seats):** RL needs only the tokenizer + one SFT checkpoint
  (`model_N.pt` + `meta_N.json`). A teammate runs `modal volume get` on `nanochat_cache/a4/<pretrain-tag>/tokenizer` and
  `.../chatsft_checkpoints/<pretrain-tag>`; you run `modal volume create nanochat-vol` and
  `modal volume put` to the **same paths**. Check with `modal volume ls nanochat-vol nanochat_cache/a4`.
- **W&B:** for now use your own entity on the **CoreWeave W&B server** (`forge.coreweave.com/wandb`), merged into
  the team entity later. Checked 2026-11-12: karkabbage's secret logs to `limkar-university-of-toronto/nanochat-a4`.
  1. Get your API key from your CoreWeave W&B account settings.
  2. `modal secret create nanochat-secrets WANDB_API_KEY=<key> --force`.
  3. `modal run a4/part3/modal_rl.py --check-wandb` (CPU only).
  4. Locally: `python3 -m pip install wandb && wandb login`.
  - Migrating later: the team entity (`alessia-ruberto04-university-of-toronto`) is on the **same** server, so
    if you're a member of both, move runs in the W&B UI (select runs → Move). Otherwise re-upload the raw files:
    ```bash
    modal volume get nanochat-vol nanochat_cache/a4/<base>/chatrl_logs/<run>/wandb ./a4/outputs/chatrl_logs/<run>/wandb
    WANDB_BASE_URL=<team api url> WANDB_API_KEY=<team key> \
      wandb sync --entity <team-entity> --project nanochat-a4 ./a4/outputs/chatrl_logs/<run>/wandb/run-*
    ```
    Don't delete run dirs on the volume until the sync is done.

## 10. Commands (run from repo root)

```bash
R=a4/part3/modal_rl.py
SFT="--base a4-d20-sft-compare-s42-original --sft-tag a4-d20-sft-compare-s42-original --sft-step 467"
modal run $R --check-wandb                                          # W&B key works (CPU)
modal run $R $SFT --run a4-rl-smoke-1 --smoke                       # L4, 4 steps + tiny eval; waits for errors
modal run --detach $R $SFT --run a4-rl-baseline                     # Part 3: 8xH100, 467 steps, then greedy evals (RL + SFT)
modal run $R --base a4-d20-sft-compare-s42-original --eval-only rl --run a4-rl-baseline --eval-step 240   # matched-step eval
modal run --detach $R $SFT --run rl-format --reward format --stop-step 240 --group part4 --no-eval-sft     # Part 4 pattern
modal volume get nanochat-vol nanochat_cache/a4/a4-d20-sft-compare-s42-original/chatrl_logs/a4-rl-baseline ./a4/outputs/chatrl_logs/a4-rl-baseline
python a4/part3/analyze_rl.py --log-dir a4/outputs/chatrl_logs/a4-rl-baseline --name ours --out a4/analysis/out
cd a3/nanochat && python -m pytest tests/test_gsm8k_rewards.py   # reward tests
```
Windows teammates: prefix with `a4/.venv/Scripts/python.exe -X utf8 -m` (see `a4/README.md`).

## 11. Timeline (target: all core runs done **Sat Nov 14 evening**; hard stop for experiments **Thu Nov 19**)

GPU time is not the bottleneck (~10 h of 8×H100 wall-clock for all core runs). The bottlenecks are the
Part 4 reward choice and the Part 5 distillation code. Three choices keep Saturday possible:
1. Part 5's teacher is the **Part 3 baseline** RL checkpoint, so Part 5 does not wait for Part 4.
2. The Part 4 reward choice starts from the baseline's **live logs** (the volume commits every 10 min),
   not from the finished run.
3. Clustering, LLM-judge labels, guardrail/OOD evals and stretch runs move to Sun–Thu.

**Parts 3–4 (karkabbage + Erin)**

| When | Engineer hat | Analyst hat |
|---|---|---|
| Thu 12 night | commit → **L4 smoke** (§10) → check it against the smoke checklist below → with the user's OK, **launch `a4-rl-baseline` overnight** (8×H100, ~2–2.5 h, ~$50–65) | — |
| Fri 13 morning | pull baseline logs; remaining W&B extras (§8) | error counts from the live baseline logs → **pick ≥2 rewards by noon**, with counts |
| Fri 13 afternoon | reward entries + hacking tests; smoke each; launch the **3 Part 4 runs** with `--stop-step 240` (in parallel if the workspace's GPU limit allows) + baseline step-240 eval | overlay vs Karpathy's curves; zero-variance and pass@1-vs-pass@8 analyses |
| Fri 13 night–Sat 14 | watch runs; kill clearly broken ones at the step-60 eval | Part 4 comparisons as runs finish: transition matrix, stacked bars, summary table |
| **Sat 14 evening** | **all Part 3–4 runs and evals finished** | first full set of Part 3–4 figures |
| Sun 15–Wed 18 | slack: reruns, stretch runs (§4), guardrail/OOD evals | stats (CIs, paired tests), figure polish (optional: agent labels + spot check) |
| **Thu 19** | **last day for any run** | final numbers frozen in `RUNS.md` / `a4/analysis/out/` |

**Parts 2 and 5 (other teammates)**, for coordination: Part 2 extra-data SFT (data conversion + overlap check,
then ~1.3 h run) Fri; Part 5 hypothesis **committed and pushed Fri**, distillation code Fri–Sat, main run +
2 ablations Sat. They need the `a4-rl-baseline` final checkpoint from us as the teacher, so tell them as soon as it lands.

**Report:** Part 1 draft and report skeleton any time; Parts 3–4 drafts Sun–Tue; full draft Thu 19;
reviewer audit Thu 19; final PDF + PR to `a4` by **Fri 20 noon**.

### Smoke-test checklist (Parts 3–4)
Run `modal run a4/part3/modal_rl.py $SFT --run a4-rl-smoke-<n> --smoke` (§10; use a new `<n>` each time).
It passes only if all of these hold:
- the command exits 0. It waits for the job, so errors print in your terminal;
- `chatrl_logs/a4-rl-smoke-<n>/` has non-empty `rollouts_rank0.jsonl` and `eval_rank0.jsonl` that parse;
- `status.json` says `completed` and records the git commit;
- `chatrl_checkpoints/a4-rl-smoke-<n>/model_000003.pt` exists, and `eval_rl.log` shows a GSM8K accuracy (on 32 problems; the smoke skips the SFT eval);
- the W&B run is in group `part3-smoke` and shows `train_accuracy`, `frac_zero_signal_groups`, `frac_truncated`;
- in every rollout row, `reward` equals the sum of `components`.

Check with `modal volume ls nanochat-vol nanochat_cache/a4/a4-d20-sft-compare-s42-original/chatrl_logs/a4-rl-smoke-<n>`.
The SFT checkpoint must be on the `nanochat-vol` of the workspace you run from (§9).

## 12. Literature map (cite where it's used)

- RL foundations: Mnih 2013, Ranzato 2015, Silver 2016, Brockman 2016, Schulman 2017 (PPO)
- RLHF / preference: Ziegler 2019, Ouyang 2022 (InstructGPT), Rafailov 2023 (DPO)
- GRPO family: Shao 2024 (DeepSeekMath), DeepSeek-R1 2025, DAPO, Dr. GRPO, GSPO, Kimi K2, Tulu 3 (RLVR)
- Scaling / systems: Khatri 2025 (ScaleRL), PipelineRL, AReaL, verl, TRL GRPO Trainer
- Distillation: Thinking Machines OPD 2025, Hübotter 2026 (SDPO), Ma 2026 (MOPD)
- Data: SmolLM2 (SmolTalk, FineMath), Cobbe 2021 (GSM8K)
- Evals: Miller 2024 / Anthropic statistical evals, Zheng 2023 (LLM-as-judge), Zhu 2025 (benchmark checklist), Willison pelicans, "Lies, Damned Lies, and Benchmarks"
- Course: Lecture 6 (training efficiency, nanochat walkthrough), Lecture 7 (evals: business vs technology metrics), Lecture 8 (RL; slide 38 = original run)
