"""Normalize both coverage engines, generate README badges, and enforce floors.

Coverage totals include unimported source files. Python's branch-aware overall
percentage is deliberately not mislabeled as line coverage. Cross-language totals
sum executable-line counts, rather than averaging package percentages.
"""

import argparse
from datetime import datetime, timezone
from html import escape
import json
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def percentage(covered, total):
    return 100.0 * covered / total if total else 100.0


def metric(lines, covered_lines, branches, covered_branches):
    return dict(lines=lines, covered_lines=covered_lines,
                line_percent=percentage(covered_lines, lines), branches=branches,
                covered_branches=covered_branches, branch_percent=percentage(covered_branches, branches))


def combine(items):
    return metric(*(sum(item[key] for item in items) for key in
                    ("lines", "covered_lines", "branches", "covered_branches")))


def python_metrics(summary):
    return metric(summary["num_statements"], summary["covered_lines"],
                  summary["num_branches"], summary["covered_branches"])


def frontend_metrics(summary):
    return metric(summary["lines"]["total"], summary["lines"]["covered"],
                  summary["branches"]["total"], summary["branches"]["covered"])


def relative_frontend_path(path):
    normalized = path.replace("\\", "/")
    marker = "/frontend/src/"
    if marker in normalized:
        return "frontend/src/" + normalized.split(marker, 1)[1]
    if normalized.startswith("src/"):
        return "frontend/" + normalized
    raise ValueError(f"unexpected frontend coverage path: {path}")


def badge(label, percent):
    value = f"{percent:.2f}%"
    color = "#16835d" if percent >= 90 else "#977300" if percent >= 75 else "#bc3535"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="210" height="24" role="img" '
        f'aria-label="{escape(label)}: {value}"><title>{escape(label)}: {value}</title>'
        '<rect width="210" height="24" rx="4" fill="#334155"/>'
        f'<path d="M140 0h66q4 0 4 4v16q0 4-4 4h-66z" fill="{color}"/>'
        '<g fill="white" text-anchor="middle" font-family="Verdana,sans-serif" font-size="11">'
        f'<text x="70" y="16">{escape(label)}</text><text x="175" y="16">{value}</text></g></svg>\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, default=ROOT / "a5/build/python-coverage.json")
    parser.add_argument("--frontend", type=Path, default=ROOT / "frontend/coverage/coverage-summary.json")
    parser.add_argument("--junit", type=Path, default=ROOT / "a5/build/pytest.xml")
    parser.add_argument("--frontend-tests", type=Path, default=ROOT / "frontend/coverage/tests.json")
    parser.add_argument("--output", type=Path, default=ROOT / "a5/evidence")
    parser.add_argument("--badges", type=Path, default=ROOT / "a5/badges")
    parser.add_argument("--min-python-lines", type=float, default=85)
    parser.add_argument("--min-python-branches", type=float, default=75)
    parser.add_argument("--min-frontend-lines", type=float, default=95)
    parser.add_argument("--min-frontend-branches", type=float, default=90)
    args = parser.parse_args()
    py = json.loads(args.python.read_text(encoding="utf-8"))
    js = json.loads(args.frontend.read_text(encoding="utf-8"))
    junit = ET.parse(args.junit).getroot()
    suites = list(junit.iter("testsuite"))
    js_tests = json.loads(args.frontend_tests.read_text(encoding="utf-8"))
    test_counts = dict(python={key: sum(int(s.get(key, 0)) for s in suites)
                                for key in ("tests", "failures", "errors", "skipped")},
                       frontend=dict(tests=js_tests["numTotalTests"], passed=js_tests["numPassedTests"],
                                     failed=js_tests["numFailedTests"], skipped=js_tests["numPendingTests"]))
    # pytest 9 includes unittest subtests in the suite's `tests` attribute, but
    # emits one testcase element per collected test. Keep the counts distinct.
    collected = len(list(junit.iter("testcase")))
    test_counts["python"]["subtests"] = max(0, test_counts["python"]["tests"] - collected)
    test_counts["python"]["tests"] = collected
    files = {name.replace("\\", "/"): {**python_metrics(info["summary"]), "missing_lines": info["missing_lines"]}
             for name, info in py["files"].items()}
    files.update({relative_frontend_path(name): frontend_metrics(info)
                  for name, info in js.items() if name != "total"})
    groups = {}
    for prefix in ("a2/pipelines/", "a2/models/", "a2/demo/", "a2/infra/", "form-analysis-model/", "frontend/src/"):
        groups[prefix] = combine([info for name, info in files.items() if name.startswith(prefix)])
    totals = dict(python=python_metrics(py["totals"]), frontend=frontend_metrics(js["total"]))
    totals["combined"] = combine(list(totals.values()))
    summary = dict(generated_at=datetime.now(timezone.utc).isoformat(),
                   commit=os.environ.get("GITHUB_SHA", "local working tree"),
                   definition="Executable-line totals; branch outcomes reported separately; see .coveragerc and frontend/vitest.config.js",
                   tests=test_counts, totals=totals, groups=groups, files=files)
    args.output.mkdir(parents=True, exist_ok=True)
    args.badges.mkdir(parents=True, exist_ok=True)
    (args.output / "coverage-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    lines = ["<!-- movemint-coverage -->", "## Test coverage", "",
        f"Source: `{summary['commit']}`. Generated: {summary['generated_at']}.", "",
        "| Scope | Covered / executable lines | Lines | Branches |", "|---|---:|---:|---:|"]
    for name, info in {**groups, "Combined": totals["combined"]}.items():
        lines.append(f"| {name} | {info['covered_lines']} / {info['lines']} | {info['line_percent']:.2f}% | {info['branch_percent']:.2f}% |")
    lines += ["", f"Python: {test_counts['python']}. Frontend: {test_counts['frontend']}.", "",
        "All application Python files under a2 and form-analysis-model and all root frontend/src JS/JSX files are included, including unimported files. Tests, virtual environments and generated model artifacts are omitted. Terraform, CSS, third-party native inference, real cameras and live cloud services are not measured by these executable-line tools.", "",
        "The combined percentage sums covered and executable lines across both languages; it is not the mean of the two percentages.", ""]
    markdown = "\n".join(lines)
    (args.output / "coverage-summary.md").write_text(markdown, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write(markdown)
    for name in ("python", "frontend", "combined"):
        (args.badges / f"{name}.svg").write_text(badge(f"{name} lines", totals[name]["line_percent"]), encoding="utf-8")
    failed = False
    for name, kind, floor in (("python", "line", args.min_python_lines), ("python", "branch", args.min_python_branches),
                               ("frontend", "line", args.min_frontend_lines), ("frontend", "branch", args.min_frontend_branches)):
        value = totals[name][kind + "_percent"]
        print(f"{name} {kind}: {value:.2f}% (minimum {floor}%)")
        failed |= value < floor
    failed |= bool(test_counts["python"]["failures"] or test_counts["python"]["errors"] or test_counts["frontend"]["failed"])
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
