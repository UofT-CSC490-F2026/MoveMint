# Assignment 3 report

Open `report.pdf` for the compiled project report. **Edit `main.tex` as the master document.** It includes Parts 1 through 5 in assignment order. Part 1 still needs its architecture diagram at `part1/figures/nanochat_d20_architecture.png` (a red placeholder shows until it is added); Part 5 includes the scaling prediction using all four calibration runs and completed paired-question comparison, with the completed d20 scaling comparison and baseline-versus-combined architecture results.

```text
main.tex                  Master document: title, parts in order, references
preamble.tex              Shared packages, formatting and macros (\code, \fillin)
references.tex            Shared bibliography for all parts
report.pdf                Compiled report
report-source.zip         Everything needed to compile main.tex
part1/part1.tex           Architecture review
part1/figures/            Part 1 architecture diagram
part2/part2.tex           Picochat ablations
part2/figures/            Part 2 W&B screenshots
part3/part3.tex           Hardware efficiency
part4/part4.tex           Context extension write-up
part4/reproducibility.tex Reproducibility appendix (not in the PDF)
part4/                    Data, generated tables, figures, data builder
part5/part5.tex           Final nanochat; inputs the part5/*.tex fragments
part5/                    Data, figures, build scripts, result notes
```

Each part lives in its own folder, `partN/`, with its write-up in `partN/partN.tex` and any figures or data beside it.

Add the remaining write-ups inside their part files. Each already has its top-level heading; use `\subsection` and `\subsubsection` within it. Keep document setup in `preamble.tex`, team names and IDs in `main.tex`, and citations in `references.tex`. Prefix labels with `p1:`, `p2:`, etc. Part 4's generated commands use `Pfour` to avoid collisions. Figures, tables, and equations are numbered by part, such as Figure 4.1.

Compile from `a3/reports` with TeX Live:

```powershell
New-Item -ItemType Directory -Force build | Out-Null
latexmk -pdf -interaction=nonstopmode -halt-on-error '-outdir=build' main.tex
Copy-Item build/main.pdf report.pdf -Force
```

The current draft is 27 pages, including references. Part 3 records the loader-selected kernel repositories and marks historical resolved revisions as unrecorded; the hardware comparison does not rule out differences between kernel implementations. Part 4 includes the training-choice rationale, a matched-target evaluation diagram, all context-gain and prefix-swap comparisons, and inspection of two regression cases. Part 5 includes the final data/architecture/hardware configuration and rationale, completed training and dataset-scope statement, the four-point scaling equation/plot using d8/d10/d12/d14, the frozen d20 prediction versus measured BPB, the d20 baseline comparison and architecture commentary, ten observed d20-correct/d12-incorrect questions, full-pool scores and reverse cases. There is no separate cover or contents page. The detailed reproducibility appendix remains in the source tree but is excluded from the PDF. Adding the unfinished parts will require revisiting the page budget.

`part5/QUESTIONS_RESULTS.md` is the readable question comparison. Its `data/` folder includes all 160 raw responses, the frozen prompts, manual grades and an 80-row CSV. Run `a3/.venv/Scripts/python.exe a3/reports/part5/build_questions.py` from the workspace root to regenerate the table from included data without compute.

`part5/SCALING_FOUR_POINT.md` describes the default d8/d10/d12/d14 analysis.
Run `a3/.venv/Scripts/python.exe a3/reports/part5/build_scaling_four.py` to
verify its frozen JSON and regenerate the current report section and plot source.
Compile `part5/figures/scaling_four_point.tex` to regenerate its figure PDF.
The four-point prediction was frozen before launching d20 evaluation.

Compiled figure PDFs and all data are included, so ordinary document builds require no Python or Modal calls. See `part4/README.md` to regenerate its tables and figures. `report-source.zip` contains the complete source tree needed to compile `main.tex`, including its data and figures, without build intermediates.

`part5/RESULTS.md` summarizes baseline d20 versus the combined architecture. Run `a3/.venv/Scripts/python.exe a3/reports/part5/build_results.py` before rebuilding the scaling section to regenerate its summary, tables and all 22 per-task differences. Raw baseline and final artifacts are included in `part5/data/baseline-d20/` and `part5/data/final-d20/`. Both reported BPB values use matched post-training evaluation. The final training manifest records an 8xH100 request and NVIDIA H200 execution; baseline requested and actual training GPU models are unrecorded. The observed loop times are retained without attributing their difference to architectural overhead.
