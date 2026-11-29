"""Render and persist a completed training run without participating in selection."""

from pathlib import Path

import joblib
import pandas as pd

from .model import FormModel
from .storage import write_json


def render_report(report: dict) -> str:
    winner = report["selected_model"]
    lines = [
        f"# Form analysis: {winner}", "", "Research candidate; threshold = 0.5.", "",
        "| Evaluation | Model | Source | Reps | Person mean BA | False alarms | Incorrect detection |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    if report.get("acceptance_gate") is not None:
        lines[2] = "Research candidate; classifier threshold = 0.5 plus experimental range-and-distance referral gate."
        lines[4:4] = ["Metrics below count gate referrals before heuristic resolution. They are not confirmed form errors. Classifier-only metrics, rejection diagnostics and gate settings are in report.json.", ""]
    for role, models in (("CV", report["cv"]), ("Test", {winner: report["test"]})):
        for name, sources in models.items():
            for source, scores in sources.items():
                values = [scores[key] for key in (
                    "participant_mean_balanced_accuracy", "false_alarm_rate", "incorrect_detection_rate",
                )]
                formatted = ["n/a" if value is None else f"{value:.3f}" for value in values]
                lines.append(
                    f"| {role} | {name} | {source} | {scores['n_reps']} | "
                    + " | ".join(formatted) + " |"
                )
    if report.get("cohort_checks"):
        lines.extend(["", "Cohort-assumed-normal flag rates (not verified form errors). Calibration reps are excluded.", "",
                      "| Source | Role | Reps assessed | Classifier flags | Form review | Pace cues | Any review |",
                      "|---|---|---:|---:|---:|---:|---:|"])
        for check in report["cohort_checks"]:
            lines.append(f"| {check['source_dataset']} | {check['split_role']} | {check['n_assessed']} | "
                         f"{check['classifier_flagged_count']} | {check['form_flagged_count']} | "
                         f"{check['pace_flagged_count']} | {check['review_flagged_count']} |")
    lines.extend(["", *[f"- {note}" for note in report["caveats"]]])
    return "\n".join(lines) + "\n"


def write_training_outputs(
    output: Path,
    *,
    model: FormModel,
    report: dict,
    cross_validation: dict[str, pd.DataFrame],
    tested: pd.DataFrame,
    example: dict,
    cohort_results: pd.DataFrame | None = None,
) -> None:
    """Create an immutable run directory only after selection and scoring finish."""
    output.mkdir(parents=True, exist_ok=False)
    joblib.dump(model, output / "model.joblib")
    for name, frame in cross_validation.items():
        frame.to_csv(output / f"cv-{name}.csv", index=False)
    tested.to_csv(output / "test.csv", index=False)
    if cohort_results is not None and not cohort_results.empty:
        cohort_results.to_csv(output / "cohort-checks.csv", index=False)
    write_json(output / "report.json", report)
    (output / "report.md").write_text(render_report(report), encoding="utf-8")
    # Pandas serializes missing numeric measurements as JSON null.
    (output / "example-input.json").write_text(
        pd.Series(example).to_json(indent=2), encoding="utf-8"
    )
