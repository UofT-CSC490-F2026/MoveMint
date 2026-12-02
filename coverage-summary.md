<!-- movemint-coverage -->
## Test coverage

Commit `1640ffa279dba8e1f1a630ed43102fd5ce3f61cf`.

| Scope | Covered / executable lines | Lines | Branches |
|---|---:|---:|---:|
| Frontend (web app) | 5626 / 6252 | 90.0% | 80.7% |
| API (backend) | 4667 / 4852 | 96.2% | 89.5% |
| Session pipeline (data_pipeline) | 2102 / 2243 | 93.7% | 82.7% |
| Form analysis (model + heuristics) | 1967 / 2098 | 93.8% | 85.7% |
| **Critical path** | 14362 / 15445 | 93.0% | 82.5% |
| Tooling (ops scripts, workers, training, offline pipelines) | 5171 / 6673 | 77.5% | 69.5% |

Tests: Python 1442 (0 failed, 0 skipped); frontend 507 (0 failed, 3 skipped).

Critical path: the code that runs when someone uses MoveMint (`CRITICAL_PATH` in `.github/scripts/summarize_coverage.py`). Every file counts, including ones no test imports. Not measured here: Terraform (`terraform test`), CSS, and the Playwright end-to-end run.
