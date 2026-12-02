"""Train and report one per-exercise form model (exercise_model) from an exercise gold folder.

Used by train_exercise.py on a laptop and by the cloud training worker. Leave-one-person-out
CV uses only the gold train_pool people; the saved model is fitted on them and scored on the
gold test people (real reps and the synthetic reps made from them). The report names the gold
run, its feature set and the SHA-256 of every input. A synthetic file must have been made
from this gold run (synthetic_arm / synthetic_leg record it).

Writes model.joblib, report.json, report.md, cv.csv, test.csv (one row per scored test rep)
and example-input.json (one test rep with its references, for a load-and-predict check).
"""

import hashlib
import json
import math
from pathlib import Path

import joblib
import pandas as pd
import pyarrow.parquet as pq
import sklearn

from data_pipeline.exercise_gold import gold_provenance
from form_analysis.exercise_model import (
    RECIPES, REFERENCE_REPS, build_table, cause_of, check_gold_version, evaluate, fit, leave_one_person_out,
    partition_table, split_references,
)

OUTPUT_FILES = ("model.joblib", "report.json", "report.md", "cv.csv", "test.csv", "example-input.json")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def synthetic_provenance(path, gold):
    """The synthetic file's checksum, generator and source roles; refuses one made from other gold."""
    metadata = pq.read_schema(path).metadata or {}
    if b"gold_provenance" not in metadata:
        raise ValueError(f"{path} does not name the gold run it was made from; "
                         "regenerate it with data_pipeline.synthetic_arm or synthetic_leg")
    made_from = json.loads(metadata[b"gold_provenance"])
    if made_from != gold:
        raise ValueError(f"{path} was made from gold {made_from['gold_run_id']} "
                         f"({made_from['sha256']}), not {gold['gold_run_id']} ({gold['sha256']})")
    return {"path": str(path), "sha256": sha256(path),
            "synthetic_version": metadata.get(b"synthetic_version", b"").decode() or None,
            "seed": int(metadata[b"seed"]) if b"seed" in metadata else None,
            "source_roles": json.loads(metadata[b"source_roles"])}


def load_rows(gold, synthetic):
    rows = pd.read_parquet(Path(gold) / "movement_features.parquet")
    if synthetic:
        extra = pd.read_parquet(synthetic)
        rows = pd.concat([rows, extra[[c for c in extra.columns if c in rows.columns or c in
                                       ("synthetic_fault", "magnitude", "source_recording_id")]]],
                         ignore_index=True)
    return rows


def rates(counts):
    """The gate's metrics from evaluate() counts; None where a class has no reps."""
    return {"false_alarm_rate": counts["false_alarms"] / counts["real_correct"] if counts.get("real_correct") else None,
            "incorrect_detection_rate": counts["caught"] / counts["real_incorrect"] if counts.get("real_incorrect") else None}


def rescore_test(model, gold, exercise_id, exclude=()):
    """Gate rates of an already-fitted model on this gold run's real held-out test reps.

    The promotion gate scores the baseline and the candidate with it on the same people: the
    candidate's test people minus `exclude` (the baseline's training people, whose reps the baseline
    has seen). The model's own clipping (recipe floor_zero_inputs) is applied. A model made for
    another gold feature set is refused: a column can keep its name but measure something else.
    """
    if model.exercise_id != exercise_id:
        raise ValueError(f"the model is for {model.exercise_id}, not {exercise_id}")
    version = gold_provenance(gold)["feature_set_version"]
    if model.input_version != version:
        raise ValueError(f"the model was trained on gold feature set {model.input_version}; this gold is {version}")
    floor_zero = tuple((model.recipe or {}).get("floor_zero_inputs", ()))
    table = build_table(pd.read_parquet(Path(gold) / "movement_features.parquet"), exercise_id, floor_zero=floor_zero)
    missing = set(model.inputs) - set(table.columns)
    if missing:
        raise ValueError(f"this gold run has no {', '.join(sorted(missing))} for the model's inputs")
    _, test = partition_table(table, pd.read_parquet(Path(gold) / "participant_splits.parquet"), exercise_id)
    test = test[~test.synthetic & ~test.participant_id.isin(set(exclude))]
    if test.empty:
        raise ValueError("every test person of this gold run was in the baseline's training group; "
                         "build the gold with the baseline's gold run as its previous run")
    counts = evaluate(model, test)
    return {"test_people": sorted(set(test.participant_id)), "test_rates": rates(counts) if counts else {}}


def plain(value):
    if hasattr(value, "item"):
        value = value.item()
    return None if isinstance(value, float) and not math.isfinite(value) else value


def example_input(rows, exercise_id, people):
    """One real rep with its person's references, from the first of `people` that has both."""
    columns = ["recording_id", "rep_index", *(column for _, column, _ in RECIPES[exercise_id]["inputs"])]
    real = rows[(rows.exercise_id == exercise_id) & rows.is_usable & rows.label_correct.notna()
                & (rows.label_source.fillna("dataset") != "synthetic")]
    references, others = split_references(real)
    for person in people:
        refs = references[references.participant_id == person]
        rest = others[others.participant_id == person].dropna(subset=columns[2:])
        if len(refs) == REFERENCE_REPS and len(rest):
            record = lambda row: {k: plain(row[k]) for k in columns}  # noqa: E731
            return {"participant_id": person, "rep": record(rest.iloc[0]),
                    "references": [record(row) for _, row in refs.iterrows()]}
    raise ValueError("No person has a scoreable rep and 3 references for the example input")


def test_rows(model, test):
    names = list(model.inputs)
    out = test[["participant_id", "recording_id", "rep_index", "label_correct", "synthetic", "synthetic_fault"]].copy()
    if test.empty:
        return out.assign(probability_incorrect=[], flagged=[], cause=[])
    out["probability_incorrect"] = model.pipeline.predict_proba(test[names])[:, 1].round(6)
    out["flagged"] = out.probability_incorrect >= model.threshold
    out["cause"] = [cause_of(model, row) if flag else None
                    for row, flag in zip(test[names].to_dict("records"), out.flagged)]
    return out


def lines(name, counts):
    out = [f"### {name}", "",
           f"- Real incorrect reps caught: {counts['caught']}/{counts['real_incorrect']}",
           f"- Real correct reps flagged (false alarms): {counts['false_alarms']}/{counts['real_correct']}", ""]
    if counts.get("synthetic"):
        out += ["| Synthetic fault | Reps | Caught | Right cause |", "|---|---|---|---|"]
        out += [f"| {fault} | {c['n']} | {c['caught']} | {c['right_cause']} |" for fault, c in counts["synthetic"].items()]
        out.append("")
    return out


def train(gold, output, *, exercise_id, synthetic=None, synthetic_weight=None, seed=490):
    """Fit, score and write the model folder; returns the report."""
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise FileExistsError(f"{output} already exists; artifacts are never overwritten")
    provenance = gold_provenance(gold)
    version = check_gold_version(exercise_id, provenance["feature_set_version"])
    synthetic_info = synthetic_provenance(synthetic, provenance) if synthetic else None
    rows = load_rows(gold, synthetic)
    table = build_table(rows, exercise_id)
    if not synthetic:
        table = table[~table.synthetic]
    splits = pd.read_parquet(Path(gold) / "participant_splits.parquet")
    # The gold run's exercise-scoped seeded split; refuses gold without one.
    train_rows, test = partition_table(table, splits, exercise_id)
    test_people = set(test.participant_id)
    # CV never sees the test people, so choices made from it leave the test score clean.
    options = {"input_version": version, "synthetic_weight": synthetic_weight, "seed": seed}
    cv_total, cv_rows = leave_one_person_out(train_rows, exercise_id, **options)
    model = fit(train_rows, exercise_id, **options)
    test_counts = evaluate(model, test)

    output.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, output / "model.joblib")
    cv_rows.to_csv(output / "cv.csv", index=False)
    test_rows(model, test).to_csv(output / "test.csv", index=False)
    example = example_input(rows, exercise_id, [*sorted(test_people), *sorted(set(table.participant_id) - test_people)])
    (output / "example-input.json").write_text(json.dumps(example, indent=2) + "\n", encoding="utf-8")
    coefficients = dict(zip(model.inputs, model.pipeline.named_steps["logistic"].coef_[0].round(3).tolist()))
    report = {"exercise_id": exercise_id, "input_version": model.input_version, "recipe": model.recipe, "seed": seed,
              "gold": str(gold), "gold_run_id": provenance["gold_run_id"], "input_sha256": provenance["sha256"],
              "synthetic": synthetic_info, "sklearn": sklearn.__version__,
              "people": int(table.participant_id.nunique()), "test_people": sorted(test_people),
              "split_version": sorted(set(splits.loc[splits.exercise_id == exercise_id, "split_version"])),
              "cv_people": sorted(set(train_rows.participant_id)), "cv_scope": "train_pool_only",
              "coefficients_per_sd": coefficients, "cv_leave_one_person_out": cv_total, "test": test_counts,
              "test_rates": rates(test_counts) if test_counts else {}}
    source = Path(gold) / "source.json"
    if source.exists():
        report["data_provenance"] = json.loads(source.read_text(encoding="utf-8"))
    report["training_rows"] = {"real": int((~train_rows.synthetic).sum()), "synthetic": int(train_rows.synthetic.sum())}
    report["test_rows"] = {"real": int((~test.synthetic).sum()), "synthetic": int(test.synthetic.sum())}
    real = rows[(rows.exercise_id == exercise_id) & (rows.label_source.fillna("dataset") != "synthetic")]
    report["data_selection"] = {"real_repetitions": len(real), "usable_real_repetitions": int(real.is_usable.sum()),
                                "unlabelled_real_repetitions_excluded": int(real.label_correct.isna().sum()),
                                "reference_reps_per_person": model.recipe["reference_reps"],
                                "evaluated_non_reference_real_repetitions": int((~table.synthetic).sum()),
                                "excluded_people_without_references": sorted(set(real.participant_id) - set(table.participant_id))}
    report["negative_direction_inputs"] = [name for name, value in coefficients.items() if value < 0]
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md = [f"# {exercise_id} form model", "",
          f"Logistic on {len(model.inputs)} inputs, each the rep minus the median of the person's "
          f"{model.recipe['reference_reps']} reference reps. Synthetic weight {model.recipe['synthetic_weight']}"
          f"{'' if synthetic else ' (no synthetic reps)'}. "
          f"{report['people']} people; test people: {', '.join(report['test_people']) or 'none'}. "
          f"Gold run {provenance['gold_run_id']} ({version}).", "",
          "Coefficients (per standard deviation): " + ", ".join(f"{k} {v:+.2f}" for k, v in coefficients.items()), ""]
    md += lines(f"Leave one person out ({len(report['cv_people'])} train_pool people)", cv_total)
    if test_counts:
        md += lines("Held-out test people (model fitted on train_pool)", test_counts)
    if report["negative_direction_inputs"]:
        md += ["### Interpretation limits", "",
               "The unconstrained classifier fitted negative coefficients for "
               + ", ".join(report["negative_direction_inputs"]) + ". These inputs therefore do not follow their "
               "intended fault direction in the fitted decision rule. Cause names are experimental; "
               "the synthetic cause counts above measure their limitations. Real data has binary labels only.", ""]
    (output / "report.md").write_text("\n".join(md), encoding="utf-8")
    return report
