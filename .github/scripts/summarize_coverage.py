"""Combine Python (pytest-cov) and frontend (Vitest) coverage into one summary, badges and floors.

The headline is the app's critical path: the code that runs when someone uses MoveMint (CRITICAL_PATH).
Ops scripts, workers, training and offline data pipelines are measured too and shown as "Tooling".
Totals count executable lines, including files no test imports; branches are reported separately. A
total sums lines across languages (not the mean of percentages). Writes build/coverage/summary/
(coverage-summary.json, coverage-summary.md for the PR comment, badges/*.svg). Exits 1 if a floor is
missed or a test failed.
"""

import argparse
from datetime import datetime, timezone
from html import escape
import json
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "build/coverage"

# The web app, the API with its migrations, and the pipeline and model modules the API image loads at
# runtime (the modules in sys.modules after importing backend.app.main and the lazily imported
# form_analysis.session_analysis, .references and .session_data, plus what SessionAnalysis and
# FeedbackRuntime import lazily: .exercise_model, .exercise_registry and .llm_feedback with its imports).
# backend/tests/test_critical_path.py fails if the API loads a repo module that is not listed here.
CRITICAL_PATH = (
    "frontend/src/", "backend/__init__.py", "backend/app/", "backend/migrations/",
    "form-analysis-heuristic/form_heuristics/",
    *(f"data_pipeline/{name}.py" for name in (
        "adapters/__init__", "adapters/frontend", "frontend", "gold", "session_cache", "session_summary",
        "shared/__init__", "shared/abduction_live", "shared/arm_features", "shared/arm_position",
        "shared/calibration", "shared/config", "shared/coordinates", "shared/dataset_mapper", "shared/features",
        "shared/gold_schema", "shared/gold_validation", "shared/leg_features", "shared/movement_features",
        "shared/rep_screen", "shared/schema", "shared/segmentation", "shared/splits", "shared/validation")),
    *(f"form-analysis-model/form_analysis/{name}.py" for name in (
        "__init__", "acceptance_gate", "arm_checks", "artifacts", "attribution", "comparisons", "contracts",
        "data", "errors", "estimators", "exercise_model", "exercise_registry", "feedback_config",
        "feedback_prompt", "feedback_runtime", "feedback_validation", "findings", "gate_tolerances",
        "joint_flags", "llm_feedback", "model", "movement_checks", "pace_checks", "paths", "personal_gate",
        "references", "runtime_config", "session_analysis", "session_data", "stance_checks")),
)
# Rows of the table, each a part of the critical path.
GROUPS = {
    "Frontend (web app)": ("frontend/src/",),
    "API (backend)": ("backend/",),
    "Session pipeline (data_pipeline)": ("data_pipeline/",),
    "Form analysis (model + heuristics)": ("form-analysis-model/", "form-analysis-heuristic/"),
}


def critical(name):
    return name.startswith(CRITICAL_PATH)


def percentage(covered, total):
    return 100.0 * covered / total if total else 100.0


def metric(lines, covered_lines, branches, covered_branches):
    return dict(lines=lines, covered_lines=covered_lines, line_percent=percentage(covered_lines, lines),
                branches=branches, covered_branches=covered_branches,
                branch_percent=percentage(covered_branches, branches))


def combine(items):
    return metric(*(sum(item[key] for item in items)
                    for key in ("lines", "covered_lines", "branches", "covered_branches")))


def python_metrics(summary):
    return metric(summary["num_statements"], summary["covered_lines"],
                  summary["num_branches"], summary["covered_branches"])


def frontend_metrics(summary):
    return metric(summary["lines"]["total"], summary["lines"]["covered"],
                  summary["branches"]["total"], summary["branches"]["covered"])


def frontend_path(path):
    normalized = path.replace("\\", "/")
    if "/frontend/src/" in normalized:
        return "frontend/src/" + normalized.split("/frontend/src/", 1)[1]
    if normalized.startswith("src/"):
        return "frontend/" + normalized
    raise ValueError(f"unexpected frontend coverage path: {path}")


def badge(label, percent):
    value = f"{percent:.1f}%"
    color = "#16835d" if percent >= 90 else "#977300" if percent >= 75 else "#bc3535"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="210" height="24" role="img" '
            f'aria-label="{escape(label)}: {value}"><title>{escape(label)}: {value}</title>'
            '<rect width="210" height="24" rx="4" fill="#334155"/>'
            f'<path d="M140 0h66q4 0 4 4v16q0 4-4 4h-66z" fill="{color}"/>'
            '<g fill="white" text-anchor="middle" font-family="Verdana,sans-serif" font-size="11">'
            f'<text x="70" y="16">{escape(label)}</text><text x="175" y="16">{value}</text></g></svg>\n')


def python_test_counts(junit_files):
    counts = dict(tests=0, failures=0, errors=0, skipped=0)
    for path in junit_files:
        root = ET.parse(path).getroot()
        for suite in root.iter("testsuite"):
            for key in ("failures", "errors", "skipped"):
                counts[key] += int(suite.get(key, 0))
        # One testcase element per collected test (a suite's `tests` also counts subtests).
        counts["tests"] += len(list(root.iter("testcase")))
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, default=BUILD / "python-coverage.json")
    parser.add_argument("--junit", type=Path, nargs="+", default=sorted(BUILD.glob("pytest-*.xml")))
    parser.add_argument("--frontend", type=Path, default=ROOT / "frontend/coverage/coverage-summary.json")
    parser.add_argument("--frontend-tests", type=Path, default=ROOT / "frontend/coverage/tests.json")
    parser.add_argument("--output", type=Path, default=BUILD / "summary")
    parser.add_argument("--min-critical-lines", type=float, default=0)
    parser.add_argument("--min-python-lines", type=float, default=0)
    parser.add_argument("--min-frontend-lines", type=float, default=0)
    args = parser.parse_args()

    py = json.loads(args.python.read_text(encoding="utf-8"))
    js = json.loads(args.frontend.read_text(encoding="utf-8"))
    js_tests = json.loads(args.frontend_tests.read_text(encoding="utf-8"))
    tests = dict(python=python_test_counts(args.junit),
                 frontend=dict(tests=js_tests["numTotalTests"], failed=js_tests["numFailedTests"],
                               skipped=js_tests["numPendingTests"]))

    files = {name.replace("\\", "/"): python_metrics(info["summary"]) for name, info in py["files"].items()}
    files.update({frontend_path(name): frontend_metrics(info) for name, info in js.items() if name != "total"})
    on_path = {name: info for name, info in files.items() if critical(name)}
    groups = {label: combine([info for name, info in on_path.items() if name.startswith(prefixes)])
              for label, prefixes in GROUPS.items()}
    totals = dict(critical=combine(list(on_path.values())),
                  python=combine([info for name, info in on_path.items() if not name.startswith("frontend/")]),
                  frontend=frontend_metrics(js["total"]),
                  tooling=combine([info for name, info in files.items() if not critical(name)]))

    commit = os.environ.get("GITHUB_SHA", "local working tree")
    summary = dict(generated_at=datetime.now(timezone.utc).isoformat(), commit=commit,
                   tests=tests, totals=totals, groups=groups, files=files)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "coverage-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    py_tests, fe_tests = tests["python"], tests["frontend"]
    lines = ["<!-- movemint-coverage -->", "## Test coverage", "", f"Commit `{commit}`.", "",
             "| Scope | Covered / executable lines | Lines | Branches |", "|---|---:|---:|---:|"]
    for name, info in {**groups, "**Critical path**": totals["critical"],
                       "Tooling (ops scripts, workers, training, offline pipelines)": totals["tooling"]}.items():
        lines.append(f"| {name} | {info['covered_lines']} / {info['lines']} | "
                     f"{info['line_percent']:.1f}% | {info['branch_percent']:.1f}% |")
    lines += ["",
              f"Tests: Python {py_tests['tests']} ({py_tests['failures'] + py_tests['errors']} failed, "
              f"{py_tests['skipped']} skipped); frontend {fe_tests['tests']} ({fe_tests['failed']} failed, "
              f"{fe_tests['skipped']} skipped).", "",
              "Critical path: the code that runs when someone uses MoveMint (`CRITICAL_PATH` in "
              "`.github/scripts/summarize_coverage.py`). Every file counts, including ones no test imports. "
              "Not measured here: Terraform (`terraform test`), CSS, and the Playwright end-to-end run.", ""]
    markdown = "\n".join(lines)
    (args.output / "coverage-summary.md").write_text(markdown, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write(markdown)

    badges = args.output / "badges"
    badges.mkdir(exist_ok=True)
    for name, label in (("critical", "critical path"), ("python", "critical-path python"),
                        ("frontend", "frontend src")):
        (badges / f"{name}.svg").write_text(badge(label, totals[name]["line_percent"]), encoding="utf-8")

    failed = bool(py_tests["failures"] or py_tests["errors"] or fe_tests["failed"])
    for name, floor in (("critical", args.min_critical_lines), ("python", args.min_python_lines),
                        ("frontend", args.min_frontend_lines)):
        value = totals[name]["line_percent"]
        print(f"{name} lines: {value:.2f}% (floor {floor}%)")
        failed |= value < floor
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
