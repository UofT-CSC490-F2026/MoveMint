# Assignment 3 report

Open `report.pdf` for the compiled project report. **Edit `main.tex` as the master document.** It includes Parts 1 through 5 in assignment order. Parts 1, 2 and 3 have placeholders; Part 5 includes the frozen three-point scaling prediction and completed paired-question comparison, with actual scaling comparisons and other subsections pending.

```text
main.tex                         Compact title, ordered parts, references
preamble.tex                     Shared packages, formatting, generated commands
sections/part1.tex                Architecture review
sections/part2.tex                Picochat ablations
sections/part3.tex                Hardware efficiency
sections/part4.tex                Completed context-extension write-up
sections/part5.tex                Final nanochat
appendices/part4_reproducibility.tex
references.tex                   Shared bibliography for all parts
part4/                           Data, generated tables, figures, data builder
```

Add the remaining write-ups inside their corresponding section files. Each already has its top-level heading; use `\subsection` and `\subsubsection` within it. Keep document setup in `preamble.tex`, team names and IDs in `main.tex`, and citations in `references.tex`. Prefix labels with `p1:`, `p2:`, etc. Part 4's generated commands use `Pfour` to avoid collisions. Figures, tables, and equations are numbered by part, such as Figure 4.1.

Compile from `a3/reports` with TeX Live:

```powershell
New-Item -ItemType Directory -Force build | Out-Null
latexmk -pdf -interaction=nonstopmode -halt-on-error '-outdir=build' main.tex
Copy-Item build/main.pdf report.pdf -Force
```

The current draft is six pages, including references and placeholders. Part 4 includes the training-choice rationale, a matched-target evaluation diagram, all context-gain and prefix-swap comparisons, and inspection of two regression cases. Part 5 includes the three-point scaling equation/plot and frozen d14/d20 predictions, ten observed d20-correct/d12-incorrect questions, full-pool scores and reverse cases. There is no separate cover or contents page. The detailed reproducibility appendix remains in the source tree but is excluded from the PDF. Adding the unfinished parts will require revisiting the page budget.

`part5/QUESTIONS_RESULTS.md` is the readable question comparison. Its `data/` folder includes all 160 raw responses, the frozen prompts, manual grades and an 80-row CSV. Run `a3/.venv/Scripts/python.exe a3/reports/part5/build_questions.py` from the workspace root to regenerate the table from included data without compute.

`part5/SCALING_PREDICTION.md` describes the prediction using d8/d10/d12 only.
Run `a3/.venv/Scripts/python.exe a3/reports/part5/fit_scaling.py` from the
workspace root to regenerate its tables and plot source. Existing frozen
prediction JSON is verified and retained rather than overwritten. Recompile
`part5/figures/scaling_three_point.tex` with LaTeX to regenerate the standalone
figure PDF. The leave-one-out range is a sensitivity check, not a confidence
interval. Any later four-point fit must be saved separately.

Compiled figure PDFs and all data are included, so ordinary document builds require no Python or Modal calls. See `part4/README.md` to regenerate its tables and figures. `report-source.zip` contains the complete source tree needed to compile `main.tex`, including its data and figures, without build intermediates.
