# Part 4 report assets

The write-up is `../sections/part4.tex`, included by the project-wide `../main.tex`. It has no separate title, abstract, preamble, or bibliography. The project PDF is `../report.pdf`.

Standalone figures are in `figures/`; raw result JSON and the complete extracted training-update sequence are in `data/`. `data/run.json` identifies the reported run. Generated commands use the `Pfour` prefix and document labels use `p4:`. The training plot's horizon and transition are generated from the run settings; the evaluation plot uses automatic vertical limits.

The reported run is `20261105T030113_549674Z_part4`: 60,000 short updates plus 15,000 continuation updates, 153.6M token exposures, one A10, 54.00 minutes, and estimated compute of US$1.28. It replaces the smaller pilot in the report. The pilot remains separately under `a3/outputs/20261104T235507_598465Z_part4` in the original workspace. `data/execution_summary.json` records observed epochs, training time, and pricing assumptions.

The expanded evaluation includes `figures/eval_windows.tex` (a native TikZ diagram), generated context-gain and prefix-swap rows in `generated/context_diagnostics.tex`, and `data/regression_cases.json`. The case record identifies the two largest 512-token regressions and their saved NLL at each length. Their text was inspected locally using the original validation shard and tokenizer, with both hashes checked against the evaluation/preflight records. No new model evaluation or training was run for this revision.

To regenerate tables from the archived data (no Modal calls), run from the repository root:

```powershell
a3/.venv/Scripts/python.exe a3/reports/part4/build_data.py
```

To import a completed run, add `--run-dir a3/outputs/RUN_ID` to the builder command. It verifies the full update sequence and the preflight/evaluation document hashes before generating report tables. With no argument it uses the included data, without requiring the original outputs folder.

If plot data change, regenerate the figure PDFs from `a3/reports`:

```powershell
New-Item -ItemType Directory -Force build | Out-Null
Push-Location part4/figures
pdflatex -interaction=nonstopmode -halt-on-error '-output-directory=../../build' training_curve.tex
pdflatex -interaction=nonstopmode -halt-on-error '-output-directory=../../build' evaluation.tex
Pop-Location
Copy-Item build/training_curve.pdf part4/figures/training_curve.pdf -Force
Copy-Item build/evaluation.pdf part4/figures/evaluation.pdf -Force
```

Then compile `main.tex` using `../README.md`. Archived data support regeneration even when the original ignored `a3/outputs/` folder is unavailable. A new training run is not required.
