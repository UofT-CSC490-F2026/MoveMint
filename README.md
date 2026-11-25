# MoveMint

[![Python executable-line coverage](a5/badges/python.svg)](a5/evidence/coverage-summary.md)
[![Frontend executable-line coverage](a5/badges/frontend.svg)](a5/evidence/coverage-summary.md)
[![Combined executable-line coverage](a5/badges/combined.svg)](a5/evidence/coverage-summary.md)

Train and evaluate sit-to-stand correctness classifiers with
[form-analysis-model](form-analysis-model/README.md). The guide also explains the
additional labels needed for specific natural-language correction feedback.

Run all Python tests from the repository root with `python -m pytest --cov`
after installing `a5/requirements-test.txt`. Run the React tests with
`npm ci --prefix frontend` and `npm run test:coverage --prefix frontend`.
See [A5 reproduction instructions](a5/README.md) and the [Parts 1–4 report](a5/a5.pdf).

The [coverage workflow](.github/workflows/coverage.yml) checks Python and frontend
coverage on pushes and PRs, uploads HTML/XML/JSON reports, and adds a coverage table
to the job summary. Same-repository PRs receive an updated coverage comment; fork
PRs retain the checks, summary and artifacts. Successful default-branch pushes
refresh the badges above and the linked summary using the repository token.
Badge publication requires repository rules to permit the bot's generated commit.
