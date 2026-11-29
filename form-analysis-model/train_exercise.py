"""Train and check a separate form model for shoulder or side-leg abduction.

    python form-analysis-model/train_exercise.py --exercise shoulder_abduction \
        --gold data/gold/<exercise gold run> --synthetic data/synthetic/shoulder-abduction.parquet \
        --output form-analysis-model/artifacts/shoulder-abduction-v1

Writes model.joblib, report.json, report.md and cv.csv. Leave-one-person-out CV uses
only gold train_pool people and their assigned folds; the saved model is fitted on them and scored
on the gold test people (real reps and the synthetic reps made from them).
"""

import argparse
import json
from pathlib import Path
import sys

import joblib
import pandas as pd
import sklearn

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.exercise_model import (  # noqa: E402
    RECIPES, build_table, evaluate, fit, leave_one_person_out, partition_table,
)


def load_rows(gold, synthetic):
    rows = pd.read_parquet(Path(gold) / "movement_features.parquet")
    if synthetic:
        extra = pd.read_parquet(synthetic)
        rows = pd.concat([rows, extra[[c for c in extra.columns if c in rows.columns or c in
                                       ("synthetic_fault", "magnitude", "source_recording_id")]]],
                         ignore_index=True)
    return rows


def lines(name, counts):
    out = [f"### {name}", "",
           f"- Real incorrect reps caught: {counts['caught']}/{counts['real_incorrect']}",
           f"- Real correct reps flagged (false alarms): {counts['false_alarms']}/{counts['real_correct']}", ""]
    if counts.get("synthetic"):
        out += ["| Synthetic fault | Reps | Caught | Right cause |", "|---|---|---|---|"]
        out += [f"| {fault} | {c['n']} | {c['caught']} | {c['right_cause']} |" for fault, c in counts["synthetic"].items()]
        out.append("")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exercise", choices=tuple(RECIPES), default="shoulder_abduction")
    parser.add_argument("--gold", required=True)
    parser.add_argument("--synthetic", help="Synthetic reps parquet (synthetic_arm or synthetic_leg); omit for real-only")
    parser.add_argument("--synthetic-weight", type=float)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)

    output = Path(args.output)
    if output.exists() and any(output.iterdir()):
        parser.error(f"{output} already exists; artifacts are never overwritten")
    rows = load_rows(args.gold, args.synthetic)
    table = build_table(rows, args.exercise)
    if not args.synthetic:
        table = table[~table.synthetic]
    splits = pd.read_parquet(Path(args.gold) / "participant_splits.parquet")
    train, test = partition_table(table, splits, args.exercise)
    test_people = set(test.participant_id)
    cv_total, cv_rows = leave_one_person_out(train, args.exercise, synthetic_weight=args.synthetic_weight)
    model = fit(train, args.exercise, synthetic_weight=args.synthetic_weight)
    test_counts = evaluate(model, test)

    output.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, output / "model.joblib")
    cv_rows.to_csv(output / "cv.csv", index=False)
    coefficients = dict(zip(model.inputs, model.pipeline.named_steps["logistic"].coef_[0].round(3).tolist()))
    report = {"exercise_id": args.exercise, "input_version": model.input_version, "recipe": model.recipe,
              "gold": str(args.gold), "synthetic": args.synthetic, "sklearn": sklearn.__version__,
              "people": int(table.participant_id.nunique()), "test_people": sorted(test_people),
              "split_version": sorted(set(splits.loc[splits.exercise_id == args.exercise, "split_version"])),
              "cv_people": sorted(set(train.participant_id)), "cv_scope": "train_pool_only",
              "coefficients_per_sd": coefficients, "cv_leave_one_person_out": cv_total, "test": test_counts}
    provenance = Path(args.gold) / "source.json"
    if provenance.exists():
        report["data_provenance"] = json.loads(provenance.read_text(encoding="utf-8"))
    report["training_rows"] = {"real": int((~train.synthetic).sum()), "synthetic": int(train.synthetic.sum())}
    report["test_rows"] = {"real": int((~test.synthetic).sum()), "synthetic": int(test.synthetic.sum())}
    real = rows[(rows.exercise_id == args.exercise) & (rows.label_source.fillna("dataset") != "synthetic")]
    report["data_selection"] = {"real_repetitions": len(real), "usable_real_repetitions": int(real.is_usable.sum()),
                              "reference_reps_per_person": model.recipe["reference_reps"],
                              "evaluated_non_reference_real_repetitions": int((~table.synthetic).sum()),
                              "excluded_people_without_references": sorted(set(real.participant_id) - set(table.participant_id))}
    report["negative_direction_inputs"] = [name for name, value in coefficients.items() if value < 0]
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md = [f"# {args.exercise} form model", "",
          f"Logistic on {len(model.inputs)} inputs, each the rep minus the median of the person's "
          f"{model.recipe['reference_reps']} reference reps. Synthetic weight {model.recipe['synthetic_weight']}. "
          f"{report['people']} people; test people: {', '.join(report['test_people']) or 'none'}.", "",
          "Coefficients (per standard deviation): " + ", ".join(f"{k} {v:+.2f}" for k, v in coefficients.items()), ""]
    md += lines("Leave one person out (train pool only)", cv_total)
    if test_counts:
        md += lines("Held-out test people (model fitted on train_pool)", test_counts)
    if report["negative_direction_inputs"]:
        md += ["### Interpretation limits", "",
               "The unconstrained classifier fitted negative coefficients for "
               + ", ".join(report["negative_direction_inputs"]) + ". These inputs therefore do not follow their "
               "intended fault direction in the fitted decision rule. Cause names are experimental; "
               "the synthetic cause counts above measure their limitations. Real data has binary labels only.", ""]
    (output / "report.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
