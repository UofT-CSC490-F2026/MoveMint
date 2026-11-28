# Review brief: cloud pipeline PRs 1–4 and Phase 2

You are reviewing a stack of 4 PRs (review-only PR `a2-cloud-pipeline-4` → `main`) and the plan in
`docs/cloud-pipeline-plan.md`. Read the plan first. Findings go to a highly technical audience
(course staff grading a final project), so be specific: file:line, what's wrong, the fix.

## Course grading criteria (high level, for the whole app and repo)

These apply to the whole project, not just this stack. Judge how the stack helps or hurts each one
at repo level, e.g. whether its docs fit the repo's README structure, and whether its tests run in
the repo's CI.

- Code clarity and organization
- Documentation and README
- Testing and code coverage
- Infrastructure as Code and deployment scripts
- Benchmarking code: functionality and reproducibility
- Report: technical approach and design, experiments with key metrics and ablations against a strong
  baseline (what worked and what didn't), future work

## What to review for

1. **Correctness:** bugs, race conditions, broken resume or retry paths, IAM gaps, Terraform that
   would recreate or destroy live resources.
2. **Concision:** code, comments and docs that could be shorter: duplication, dead code,
   over-long functions, wordy docstrings or READMEs. Suggest the shorter version.
3. **Industry-standard organization and style:** module boundaries, naming, file layout, Terraform
   module conventions (inputs, outputs, `versions.tf`, tests), Python structure (CLI vs library
   code, argparse layout), test organization. Flag what a senior engineer would restructure.
4. **Phase 2 readiness:** does the code make the planned steps easy? The `a2/` move to `infra/`,
   `data-pipeline/`, `data/`; an exercise registry built on `exercises/*.json`; more exercises and
   sources (UI-PRMD `m07`, KINECAL balance, YouTube calf raise). Flag hard-coded `sit_to_stand`,
   `a2/` paths, or single-exercise assumptions that will get in the way.
5. **Design choices:** are they reasonable for a small, cheap demo that can scale later? Say where
   one isn't, and why.
6. **Future use in the app:** anything that will cause trouble once the backend serves models or
   lands real patient sessions in S3, e.g. model loading, versioning, privacy and deletion, cost.
7. **Reproducibility and benchmarks:** can a reader rerun a training run and get the same model and
   metrics? Is the gate a strong enough baseline comparison? Are ablations possible from recipe options?

## The stack

| PR | Branch (base) | Scope |
|---|---|---|
| 1 | `a2-cloud-pipeline` (`main`) | KINECAL silver in the cloud; gold accepts KINECAL; cloud training runs `form-analysis-model`'s trainer; a gate against a frozen baseline run; `run` command (silver → gold → training); Terraform CI on PRs |
| 2 | `a2-cloud-pipeline-2` (PR 1) | `modules/chain`: a parent Step Functions state machine runs the chain in AWS (resumable); `modules/alerts`; `seed clinical` copies UI-PRMD `m05` to S3 once with provenance; `run --s3-sources` |
| 3 | `a2-cloud-pipeline-3` (PR 2) | YouTube blocks AWS IPs: videos are downloaded on a laptop, then `seed youtube` copies them to S3 (`--from-run` copies inside S3) |
| 4 | `a2-cloud-pipeline-4` (PR 3) | `workflow promote` copies a registered training run into `form-analysis-model/artifacts/<name>/` with `cloud-run.json`; retires `modules/clinical_compute` (cluster `moved` into `modules/network`); workflow alerts via `modules/alerts` with `moved` blocks |

About 60 files, +3.5k/−0.9k lines, mostly `a2/infra/` (`modules/`, `envs/`, `scripts/`, `worker/`,
`tests/`), plus `a2/pipelines/kinecal.py`, small `form-analysis-model` edits, and docs.

## How it works (so you can judge it)

- Every run pins its inputs (S3 version, size, SHA-256). Outputs are written once; verify reruns the
  step and compares outputs byte for byte; `SUCCESS.json` is the write-once acceptance record.
- Training runs the app's own trainer (`form_analysis.training`) on an accepted gold run. The gate
  compares held-out rates with a frozen baseline run (±0.05); a failed gate is recorded as rejected.
- The app loads models from git; `promote` plus a commit ships one.
- Tested: 78 infra Python tests (`.venv/bin/python -m pytest a2/infra/tests`); Terraform fmt,
  validate and module tests. Dev is deployed with PR 4 and a re-plan is clean. Real dev chains
  `chain-sts-002` and `chain-sts-004` ran every stage. Prod isn't applied.

## Settled decisions (note concerns, but don't relitigate)

- us-east-2 only (account restriction); cheapest setup: Fargate, S3, Step Functions, no NAT.
- Parent state machine rather than EventBridge chaining; Terraform CI runs on PRs only.
- References are chosen by label in training (`2ef07d4`), standing in for the app's
  clinician-approved baseline session.
- Phase 2 order: PRs 1–4 merge, then the `a2/` move (tag `a2-final`; `a2/` keeps `a2.pdf`), then
  the exercise registry and new exercises.

## Parallel branch: `origin/final-proj-form-analysis-model`

Active app and model work that continues during Phase 2. Inspect it with `git show` / `git grep`
on the remote ref (run `git fetch` first). Report:
- files both it and the stack touch, and conflicts the `a2/` move will cause (it imports
  `a2.pipelines…` and `a2.demo`; so does `backend/app/live_inference.py` and `sessions.py`);
- schema, feature or `exercises/*.json` changes the pipeline or cloud training would need;
- anything that breaks promote (`artifacts/` layout, `form_analysis/paths.py`) or the trainer contract.

## Output

1. Code findings, most severe first, grouped by the 7 areas above.
2. A short Phase 2 section: compatible or not, risks from the parallel branch, changes to the plan.
3. Top 3–5 improvements that would most raise the grade.
