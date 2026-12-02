# MoveMint final report

`report/` is the report directory linked from the root README. Experiment inputs,
reproduction limits, and figure-generation commands are in [README-experiments.md](README-experiments.md).

`main.tex` is the entry point. The current draft includes an abstract, the introduction
and problem statement, and related work (academic and industry), as requested in
Part Two of `final-proj-requirements.pdf`. Edit the files in `sections/`; references
live in `references.bib`.

The abstract is in `sections/abstract.tex` and summarizes the current report,
including the team-reported development latency comparison.

The introduction describes two intended routes: general self-directed preventative
routines without clinician onboarding, and clinician-supported schedules with
specified exercises, sets, repetitions, and days. It connects this vision to
Canadian population aging, physiotherapy workforce pressures, geographic access,
and an interface accommodating limited digital experience and changes in memory
or thinking. General routines and fall detection with emergency-contact alerts
are described as future work, consistent with the current documented prototype.

From this directory, with TeX Live and BibTeX installed:

```powershell
latexmk -pdf -interaction=nonstopmode -halt-on-error -outdir=build main.tex
Copy-Item build/main.pdf main.pdf
```

`main.pdf` is the reading copy. Auxiliary files stay in the ignored `build/` folder.

The title uses `assets/movemint-logo.pdf`, a vector export of the frontend's mint
SVG. To refresh it after a logo change, run `node report/scripts/export-logo.cjs`
from the repository root before compiling.

## A2 diagrams reused and checked

The compact TikZ figures in `figures/` adapt the A2 diagrams rather than copying
outdated implementation labels. They compile directly with the report.

| A2 concept | Current implementation checked | Treatment in report |
|---|---|---|
| `a2/diagrams/pipeline.md`: raw → silver → gold → models | `data_pipeline/shared/schema.py`, `data_pipeline/gold.py`, `data_pipeline/frontend.py`, `backend/app/coaching.py` | Preserve the two lanes; show application assessment as implemented and selected models released with the API |
| `a2/diagrams/schema-overview.md`: shared pose and rep tables | `data_pipeline/shared/schema.py`, `data_pipeline/shared/gold_schema.py`, `data_pipeline/exercise_gold.py` | Summarize the three silver tables and rep-level gold; omit old schema versions and exhaustive field diagrams |
| A2 report cloud process → verify → record architecture | `infra/modules/workflow/main.tf`, `infra/modules/workflow/iam.tf`, `infra/worker/workflow_worker.py` | Preserve stage separation, version-pinned inputs, and write-once accepted-run records |

`a2/README.md` documents the move to `data_pipeline/diagrams/`. The old sources are
also available at the `a2-final` tag. Old diagram labels for the standard-library
demo server, LightGBM-only training choices, JSON-only model exports, and planned
application scoring are not treated as descriptions of the final application.

The draft adapts the motivation and landscape analysis from `../a1/a1.pdf`
(source: `../a1/a1.tex`) and the scope, dataset assessment, shared pipeline,
person-relative features, and reproducibility work from `../a2/a2.pdf`. Current
product and component documentation informed the patient/clinician workflow.
External clinical, technical, and product claims were checked against the sources
linked in the bibliography on November 30, 2026. EGCN adds an academic method
comparison to the earlier landscape analysis.

Before completing the report:

- Add technical approach/design, experiments/metrics/results, future work, and a
  one-page team reflection connecting the project to course material. Commented
  section headings in `main.tex` mark the remaining structure.
- Reconcile exercise coverage and deployment claims with the final implementation.
  Sit-to-stand is described as the starting scope, rather than an exhaustive claim
  about final exercise coverage.
- Update the abstract as final evaluation results are added. A2 metrics describe an earlier
  model and are deliberately not presented as final results.
- Preserve the distinction between project goals, implemented features, and
  measured outcomes. A1's press-release testimonials and illustrative outcome
  claims are not evidence. No clinical or adherence improvement is claimed here.
- Keep the full report **under 12 pages**, including figures and appendices but
  excluding references. Keep the literature review brief and reserve most space
  for technical work, infrastructure, and evaluation.
