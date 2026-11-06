# A3 report

[`report.pdf`](report.pdf) is the compiled report (28 pages). `main.tex` is the master document; it includes the five parts in order.

```text
main.tex, preamble.tex, references.tex   Master document, shared packages/macros, bibliography
partN/partN.tex                          Write-up for Part N (Part 5 inputs part5/*.tex fragments)
partN/figures/                           Figures for that part
part4/, part5/                           Also hold result data and the scripts that generate tables and figures
```

Conventions: put each part's text in `partN/`, use `\subsection` and below, prefix labels with `pN:`, and cite from `references.tex`. Figures and tables are numbered by part (Figure 4.1).

## Build

From `a3/reports` with TeX Live:

```powershell
latexmk -pdf -interaction=nonstopmode -halt-on-error '-outdir=build' main.tex
Copy-Item build/main.pdf report.pdf -Force
```

All data and compiled figure PDFs are committed, so building needs no Python or Modal.

## Regenerating generated content

Only needed if the underlying data change. Run from the repository root:

| Script | Regenerates |
|---|---|
| `part4/build_data.py` | Part 4 tables and plot data (see [part4/README.md](part4/README.md)) |
| `part5/build_scaling_four.py` | Verifies the frozen four-point fit; writes `scaling_four_point.tex`, `SCALING_FOUR_POINT.md` and the plot source |
| `part5/build_results.py` | d20 baseline-vs-final table and text (`results.tex`, `RESULTS.md`, `data/d20_*`) |
| `part5/build_task_figure.py`, `part5/build_training_figure.py` | `figures/d20_task_deltas.pdf`, `figures/d20_training_loss.pdf` (need `pdflatex`) |
| `part5/build_questions.py` | Question table (`emergent_abilities.tex`, `QUESTIONS_RESULTS.md`) |

`part4/reproducibility.tex` is kept in the source but not included in the PDF.
