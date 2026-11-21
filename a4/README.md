# A4: RL-ing nanochat

**Submission: [`A4.pdf`](A4.pdf)** (built from [`report/`](report/)). The assignment handout is
[`handout.pdf`](handout.pdf).

All training code runs on Modal and reuses the nanochat source in `a3/nanochat` (RL logging, the
`--reward` flag and the reward functions live there: `scripts/chat_rl.py`, `tasks/gsm8k_rewards.py`).
W&B project: `nanochat-a4`. Run every command from the repository root.

## Where each part lives

| Part | Report section | Code | Results and notes |
|---|---|---|---|
| Prerequisite: baseline d20 pretraining | used in Parts 2-5 | [`prereqs/modal_pretrain.py`](prereqs/) | [`prereqs/README.md`](prereqs/README.md) |
| 1. GRPO and RL review | `report/a4.tex` | none (reading of `chat_rl.py`) | |
| 2. SFT with extra datasets | `report/part2.tex` | [`part2/`](part2/) (SFT runner, OpenMath and UltraChat preparation, evals) | [`part2/README.md`](part2/README.md); run logs and eval results in [`outputs/`](outputs/) |
| 3. Replicating the RL run | `report/part3.tex` | [`part3/`](part3/) (`modal_rl.py`, `analyze_rl.py`, `compare_original.py`, `noise_check.py`, `h31_compare.py`) | [`part3/README.md`](part3/README.md), run ledger [`part3/RUNS.md`](part3/RUNS.md), pre-registered hypotheses [`part3/HYPOTHESES.md`](part3/HYPOTHESES.md), analysis tables in `part3/figures/` |
| 4. New reward systems | `report/part4.tex` | also in [`part3/`](part3/) (shared runner and logs): `compare_runs.py`, `compare_errors.py`, `check_claims.py`; rewards in `a3/nanochat/tasks/gsm8k_rewards.py` | H4.1-H4.3 in [`part3/HYPOTHESES.md`](part3/HYPOTHESES.md), tables in `part3/figures/part4/`, costs in `part3/costs/` |
| 5. On-policy distillation | `report/part5.tex` | [`part5/`](part5/) (`sdpo.py`, `opd.py`, `external_teacher.py`, Modal runners) | [`part5/README.md`](part5/README.md), hypothesis [`part5/hypothesis.md`](part5/hypothesis.md), pilot and external-teacher plans |

## Layout

```text
a4/
  A4.pdf            submission (copy of report/build/a4.pdf)
  handout.pdf       assignment handout
  prereqs/          baseline pretraining runner
  part2/            Part 2 code + README
  part3/            Parts 3 and 4 code, run ledger, hypotheses, analysis tables (figures/, figures/part4/)
  part5/            Part 5 code, hypothesis and plans + README
  tests/            unit tests for Parts 2 and 5 (Part 3/4 reward tests: a3/nanochat/tests/test_gsm8k_rewards.py)
  outputs/          small Part 2 logs and eval results (large RL logs are not committed)
  report/
    a4.tex          main file (Part 1 text, \input of parts 2-5, bibliography)
    part2.tex ... part5.tex, part3_bib.tex, part4_bib.tex
    figures/part2/  W&B and benchmark figures
    figures/part3/, figures/part4/
    scripts/        figure scripts
    build/          LaTeX output (git-ignored)
```

## Build the report

```bash
cd a4/report
pdflatex -output-directory=build a4.tex   # run twice for references
cp build/a4.pdf ../A4.pdf
```

## Tests

```bash
python -m unittest discover -s a4/tests -t . -v
```
