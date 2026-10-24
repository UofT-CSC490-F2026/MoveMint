"""Evaluate a saved predictions run and compare it with the frozen baseline.

Works only from the predictions Parquet written by ``a2.models.train`` plus the labels in
its gold run, so it never refits a model and can't touch test participants. For each
model x feature-set combo it reports the CV metrics with a participant-bootstrap interval,
a threshold sweep, the Brier score and the test checks. The selected combo is compared
with the baseline's selected combo and checked against a simple acceptance gate.
"""

import argparse
from datetime import datetime, timezone
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from a2.pipelines.shared.config import LOCAL_CONFIG, PROJECT_ROOT, GoldConfig

from .evaluate import METRICS, false_alarm_check, participant_metrics, summarise
from .experiment import ai_generated_participants
from .registry import REGISTRY_DIR, find_by_predictions, register
from .train import REPORTS_DIR, cv_by_source, load_gold


LOGGER = logging.getLogger("movemint.models.eval")
EVALS_DIR = PROJECT_ROOT / "a2/models/evals"
# Frozen baseline from the hand-off (a2/models/README.md, "Evaluation baseline").
BASELINE_PREDICTIONS = "20261023T035656Z.parquet"
THRESHOLDS = tuple(round(t, 2) for t in np.arange(0.05, 0.96, 0.05))
# Gate: the candidate may lose at most this much mean CV balanced accuracy ...
MAX_CV_BA_DROP = 0.02
# ... and must not raise the false-alarm rate on any single-class (senior) test set.
MAX_FALSE_ALARM_RISE = 0.0


def parse_run_id(run_id):
    """``{model_name}-{feature_set}-{timestamp}`` -> (model_name, feature_set)."""
    combo, _ = run_id.rsplit("-", 1)
    model_name, feature_set = combo.split("-", 1)
    return model_name, feature_set


def load_predictions(path, gold_base):
    """Predictions joined with labels and dataset info from the gold run they were made on."""
    predictions = pq.read_table(path).to_pandas()
    gold_runs = predictions["gold_run_id"].unique()
    if len(gold_runs) != 1:
        raise ValueError(f"{path}: expected one gold_run_id, found {sorted(gold_runs)}")
    gold = load_gold(Path(gold_base) / gold_runs[0])
    keys = gold[["recording_id", "rep_index", "y", "source_dataset", "sensor", "camera_view"]]
    frame = predictions.merge(keys, on=["recording_id", "rep_index"], how="left", validate="many_to_one")
    if frame["y"].isna().any():
        raise ValueError(f"{path}: predictions without a usable gold row in {gold_runs[0]}")
    frame["y"] = frame["y"].astype(int)
    frame["camera_view"] = frame["camera_view"].fillna("unknown")
    return frame


def bootstrap_mean(values, *, n_bootstrap, seed):
    """95% percentile interval for the mean over participants, resampling participants."""
    values = np.asarray([v for v in values if v is not None], dtype=float)
    if len(values) < 2:
        return None
    rng = np.random.default_rng(seed)
    means = rng.choice(values, size=(n_bootstrap, len(values)), replace=True).mean(axis=1)
    return {"low": float(np.percentile(means, 2.5)), "high": float(np.percentile(means, 97.5)),
            "n_bootstrap": n_bootstrap}


def threshold_sweep(cv, test):
    """CV balanced accuracy / miss rate and test false alarms if the threshold were moved.

    Read-only: shows the trade-off, never picks a threshold (picking one on test would leak).
    """
    single_class = {d: g for d, g in test.groupby("source_dataset") if g["y"].nunique() == 1}
    rows = []
    for threshold in THRESHOLDS:
        moved = cv.assign(predicted_correct=cv["predicted_proba_correct"] >= threshold)
        per_participant = [participant_metrics(g["y"], g["predicted_proba_correct"], g["predicted_correct"])
                           for _, g in moved.groupby("participant_id")]
        ba = [m["balanced_accuracy"] for m in per_participant if m["balanced_accuracy"] is not None]
        incorrect = moved[moved["y"] == 0]
        row = {"threshold": threshold,
               "cv_balanced_accuracy": float(np.mean(ba)) if ba else None,
               "cv_missed_incorrect_rate": float(incorrect["predicted_correct"].mean()) if len(incorrect) else None,
               "test_false_alarm_rate": {}}
        for dataset, group in single_class.items():
            flagged = group["predicted_proba_correct"] < threshold
            row["test_false_alarm_rate"][dataset] = float(flagged.mean())
        rows.append(row)
    return rows


def evaluate_combo(frame, *, n_bootstrap, seed):
    cv, test = frame[frame["eval_role"] == "cv_validation"], frame[frame["eval_role"] == "test"]
    model_name, feature_set = parse_run_id(frame["run_id"].iloc[0])
    cv_summary, cv_per_participant = summarise(cv)
    for name in METRICS:
        cv_summary[name]["ci95"] = bootstrap_mean([m[name] for m in cv_per_participant.values()],
                                                  n_bootstrap=n_bootstrap, seed=seed)
    cv_summary["brier"] = float(np.mean((cv["predicted_proba_correct"] - cv["y"]) ** 2))
    by_source = cv_by_source(cv, ai_generated_participants(cv)) if len(cv) else {}
    test_entries = {}
    for dataset, group in test.groupby("source_dataset", sort=True):
        entry = {"sensor": str(group["sensor"].iloc[0]), "n_reps": int(len(group)),
                 "n_participants": int(group["participant_id"].nunique())}
        if group["y"].nunique() > 1:
            entry.update(summarise(group)[0])
        else:
            entry["false_alarm_check"] = false_alarm_check(group)
            # Per participant (video) too: one video can dominate an 11-rep pool.
            entry["false_alarm_by_participant"] = {
                pid: false_alarm_check(g)["false_alarm_rate"] for pid, g in group.groupby("participant_id")}
        test_entries[dataset] = entry
    return {"run_id": str(frame["run_id"].iloc[0]), "model_name": model_name, "feature_set": feature_set,
            "threshold": float(frame["threshold"].iloc[0]), "cv": cv_summary, "cv_by_source": by_source,
            "cv_per_participant": cv_per_participant, "test": test_entries,
            "threshold_sweep": threshold_sweep(cv, test)}


def selected_run_id(predictions_path, combos, reports_dir):
    """The combo train.py selected (from its report), else the best mean CV balanced accuracy."""
    report = Path(reports_dir) / f"{Path(predictions_path).stem}.json"
    if report.exists():
        return json.loads(report.read_text(encoding="utf-8"))["selected"]["run_id"]
    ranked = sorted(combos, key=lambda c: (-(c["cv"]["balanced_accuracy"]["mean"] or 0),
                                           c["cv"]["balanced_accuracy"]["std"] or 0))
    return ranked[0]["run_id"]


def _display(path):
    path = Path(path).resolve()
    return str(path.relative_to(PROJECT_ROOT)) if path.is_relative_to(PROJECT_ROOT) else str(path)


def evaluate_run(predictions_path, gold_base, *, reports_dir=REPORTS_DIR, n_bootstrap=1000, seed=490):
    frame = load_predictions(predictions_path, gold_base)
    combos = [evaluate_combo(group, n_bootstrap=n_bootstrap, seed=seed)
              for _, group in frame.groupby("run_id", sort=True)]
    return {"predictions": _display(predictions_path), "gold_run_id": str(frame["gold_run_id"].iloc[0]),
            "feature_set_version": str(frame["feature_set_version"].iloc[0]),
            "split_version": str(frame["split_version"].iloc[0]),
            "selected_run_id": selected_run_id(predictions_path, combos, reports_dir), "combos": combos}


def _false_alarm_rates(combo):
    return {dataset: entry["false_alarm_check"]["false_alarm_rate"]
            for dataset, entry in combo["test"].items() if "false_alarm_check" in entry}


def compare(candidate, baseline):
    """Selected vs selected, plus every combo the two runs share, with paired CV differences."""
    def by_key(run):
        return {(c["model_name"], c["feature_set"]): c for c in run["combos"]}

    def selected(run):
        return next(c for c in run["combos"] if c["run_id"] == run["selected_run_id"])

    def diff(new, old):
        shared = sorted(set(new["cv_per_participant"]) & set(old["cv_per_participant"]))
        paired = [new["cv_per_participant"][p]["balanced_accuracy"] - old["cv_per_participant"][p]["balanced_accuracy"]
                  for p in shared if new["cv_per_participant"][p]["balanced_accuracy"] is not None
                  and old["cv_per_participant"][p]["balanced_accuracy"] is not None]
        new_fa, old_fa = _false_alarm_rates(new), _false_alarm_rates(old)
        # Mean CV balanced accuracy over the participants both runs scored, so a candidate that also
        # scores new participants (e.g. senior videos in CV) is compared like for like.
        both = [p for p in shared if new["cv_per_participant"][p]["balanced_accuracy"] is not None
                and old["cv_per_participant"][p]["balanced_accuracy"] is not None]
        return {
            "candidate": new["run_id"], "baseline": old["run_id"],
            "shared_cv_participants": len(both),
            "cv_balanced_accuracy_delta": float(np.mean([new["cv_per_participant"][p]["balanced_accuracy"]
                                                         for p in both]) -
                                                np.mean([old["cv_per_participant"][p]["balanced_accuracy"]
                                                         for p in both])) if both else 0.0,
            "paired_participants": len(paired),
            "participants_better": int(sum(d > 0 for d in paired)),
            "participants_worse": int(sum(d < 0 for d in paired)),
            "false_alarm_delta": {d: new_fa[d] - old_fa[d] for d in sorted(set(new_fa) & set(old_fa))
                                  if new_fa[d] is not None and old_fa[d] is not None},
        }

    new_combos, old_combos = by_key(candidate), by_key(baseline)
    selected_diff = diff(selected(candidate), selected(baseline))
    reasons = []
    if selected_diff["cv_balanced_accuracy_delta"] < -MAX_CV_BA_DROP:
        reasons.append(f"CV balanced accuracy dropped by {-selected_diff['cv_balanced_accuracy_delta']:.3f} "
                       f"(allowed {MAX_CV_BA_DROP})")
    for dataset, delta in selected_diff["false_alarm_delta"].items():
        if delta > MAX_FALSE_ALARM_RISE:
            reasons.append(f"{dataset} false-alarm rate rose by {delta:.3f}")
    return {
        "selected": selected_diff,
        "shared_combos": {f"{m}/{f}": diff(new_combos[(m, f)], old_combos[(m, f)])
                          for m, f in sorted(set(new_combos) & set(old_combos))},
        "gate": {"passed": not reasons, "reasons": reasons,
                 "rules": {"max_cv_balanced_accuracy_drop": MAX_CV_BA_DROP,
                           "max_false_alarm_rise": MAX_FALSE_ALARM_RISE}},
    }


def _fmt(value, digits=3):
    return "n/a" if value is None else f"{value:.{digits}f}"


def render_markdown(result):
    candidate, comparison = result["candidate"], result.get("comparison")
    lines = [f"# Evaluation {result['timestamp']}", "",
             f"Predictions: `{candidate['predictions']}` (gold `{candidate['gold_run_id']}`, "
             f"{candidate['feature_set_version']}, {candidate['split_version']})"]
    if result.get("baseline"):
        lines.append(f"Baseline: `{result['baseline']['predictions']}`")
    lines += ["", f"Selected: **{candidate['selected_run_id']}**", ""]
    if comparison:
        gate, selected = comparison["gate"], comparison["selected"]
        lines += ["## Gate", "", f"**{'PASS' if gate['passed'] else 'FAIL'}** "
                  f"(CV balanced accuracy may drop at most {gate['rules']['max_cv_balanced_accuracy_drop']}; "
                  "no single-class false-alarm rate may rise)", ""]
        lines += [f"- {reason}" for reason in gate["reasons"]]
        lines += [f"- Selected vs baseline selected: CV BA {selected['cv_balanced_accuracy_delta']:+.3f} over the "
                  f"{selected.get('shared_cv_participants', selected['paired_participants'])} CV participants both "
                  f"runs scored, {selected['participants_better']} participants better / "
                  f"{selected['participants_worse']} worse"]
        lines += [f"- {d} false-alarm rate {delta:+.3f}" for d, delta in selected["false_alarm_delta"].items()]
        lines.append("")
    groups = sorted({g for c in candidate["combos"] for g in c.get("cv_by_source", {})})
    if len(groups) > 1:
        lines += ["## CV by source", "",
                  "BA = mean ± std over participants with both labels; detection / FA = share of incorrect / "
                  "correct reps flagged, pooled over reps.", "",
                  "| Run | " + " | ".join(f"{g} BA | {g} detection | {g} FA" for g in groups) + " |",
                  "|---|" + "---|---|---|" * len(groups)]
        for combo in candidate["combos"]:
            cells = []
            for g in groups:
                e = combo["cv_by_source"].get(g)
                cells += (["n/a"] * 3 if e is None else
                          [f"{_fmt(e['balanced_accuracy']['mean'])} ± {_fmt(e['balanced_accuracy']['std'])}",
                           f"{_fmt(e['detection_rate'], 2)} ({e['n_incorrect']})",
                           f"{_fmt(e['false_alarm_rate'], 2)} ({e['n_correct']})"])
            lines.append(f"| {combo['run_id']} | " + " | ".join(cells) + " |")
        lines.append("")
    lines += ["## Combos", "",
              "CV = out-of-fold predictions, mean across participants with a participant-bootstrap 95% interval.", "",
              "| Run | CV balanced accuracy [95% CI] | CV ROC-AUC | CV F1 incorrect | CV Brier | Test |",
              "|---|---|---|---|---|---|"]
    for combo in candidate["combos"]:
        ba = combo["cv"]["balanced_accuracy"]
        ci = ba.get("ci95")
        ci_text = f" [{_fmt(ci['low'])}, {_fmt(ci['high'])}]" if ci else ""
        test = []
        for dataset, entry in combo["test"].items():
            if "false_alarm_check" in entry:
                test.append(f"{dataset} FA {_fmt(entry['false_alarm_check']['false_alarm_rate'], 2)}")
            else:
                test.append(f"{dataset} BA {_fmt(entry['balanced_accuracy']['mean'], 2)}")
        lines.append(f"| {combo['run_id']} | {_fmt(ba['mean'])} ± {_fmt(ba['std'])}{ci_text} | "
                     f"{_fmt(combo['cv']['roc_auc']['mean'])} | {_fmt(combo['cv']['f1_incorrect']['mean'])} | "
                     f"{_fmt(combo['cv']['brier'])} | {'; '.join(test)} |")
    selected = next(c for c in candidate["combos"] if c["run_id"] == candidate["selected_run_id"])
    datasets = sorted({d for row in selected["threshold_sweep"] for d in row["test_false_alarm_rate"]})
    lines += ["", f"## Threshold sweep ({selected['run_id']}, trained threshold {selected['threshold']})", "",
              "What would change if the threshold moved. Read-only: choosing a threshold from the test "
              "columns would leak test data.", "",
              "| Threshold | CV BA | CV missed incorrect | " + " | ".join(f"Test {d} FA" for d in datasets) + " |",
              "|---|---|---|" + "---|" * len(datasets)]
    for row in selected["threshold_sweep"]:
        lines.append(f"| {row['threshold']:.2f} | {_fmt(row['cv_balanced_accuracy'])} | "
                     f"{_fmt(row['cv_missed_incorrect_rate'])} | "
                     + " | ".join(_fmt(row["test_false_alarm_rate"][d], 2) for d in datasets) + " |")
    lines += ["", "## Caveats", "",
              "- Few CV participants: the bootstrap interval is wide and itself uncertain.",
              "- Single-class test sets (senior videos) only measure false alarms, not missed mistakes.",
              "- Test sets are tiny; lead with CV numbers.", ""]
    return "\n".join(lines)


def write_outputs(result, evals_dir):
    paths = {"json": Path(evals_dir) / f"{result['timestamp']}.json",
             "md": Path(evals_dir) / f"{result['timestamp']}.md"}
    for path in paths.values():
        if path.exists():
            raise FileExistsError(f"Output already exists: {path}")
    Path(evals_dir).mkdir(parents=True, exist_ok=True)
    paths["json"].write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    paths["md"].write_text(render_markdown(result), encoding="utf-8")
    return paths


def latest_predictions(predictions_dir):
    files = sorted(Path(predictions_dir).glob("*.parquet"))
    if not files:
        raise ValueError(f"{predictions_dir}: no predictions; run python -m a2.models.train first")
    return files[-1]


def run_evaluation(predictions, baseline, gold_base, *, reports_dir=REPORTS_DIR, n_bootstrap=1000,
                   seed=490, timestamp=None):
    timestamp = timestamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    kwargs = {"reports_dir": reports_dir, "n_bootstrap": n_bootstrap, "seed": seed}
    candidate = evaluate_run(predictions, gold_base, **kwargs)
    result = {"timestamp": timestamp, "seed": seed, "candidate": candidate}
    if baseline is not None and Path(baseline).resolve() != Path(predictions).resolve():
        result["baseline"] = evaluate_run(baseline, gold_base, **kwargs)
        result["comparison"] = compare(candidate, result["baseline"])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate saved sit-to-stand predictions against the baseline.")
    parser.add_argument("--predictions", help="Predictions Parquet (default: newest in <GOLD_OUTPUT_URI>/predictions)")
    parser.add_argument("--baseline", help=f"Baseline predictions (default: the frozen {BASELINE_PREDICTIONS})")
    parser.add_argument("--no-baseline", action="store_true", help="Skip the comparison and gate")
    parser.add_argument("--n-bootstrap", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--reports-dir", default=str(REPORTS_DIR))
    parser.add_argument("--evals-dir", default=str(EVALS_DIR))
    parser.add_argument("--register", action="store_true",
                        help="Record the gate result on the model train.py saved for these predictions; "
                             "PASS registers it and moves a2/models/registry/LATEST")
    parser.add_argument("--registry-dir", default=str(REGISTRY_DIR))
    parser.add_argument("--config", type=Path, default=LOCAL_CONFIG)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        gold_base = Path(GoldConfig.load(args.config).output_uri)
        predictions = Path(args.predictions) if args.predictions else latest_predictions(gold_base / "predictions")
        baseline = None if args.no_baseline else Path(args.baseline or gold_base / "predictions" / BASELINE_PREDICTIONS)
        result = run_evaluation(predictions, baseline, gold_base, reports_dir=args.reports_dir,
                                n_bootstrap=args.n_bootstrap, seed=args.seed)
        paths = write_outputs(result, args.evals_dir)
        for name, path in paths.items():
            LOGGER.info("Saved %s: %s", name, path)
        if "comparison" in result:
            gate = result["comparison"]["gate"]
            LOGGER.info("Gate %s%s", "PASS" if gate["passed"] else "FAIL",
                        "" if gate["passed"] else ": " + "; ".join(gate["reasons"]))
        if args.register:
            if "comparison" not in result:
                raise ValueError("--register needs the baseline comparison (drop --no-baseline)")
            model_dir = find_by_predictions(predictions, args.registry_dir)
            if model_dir is None:
                raise ValueError(f"no saved model in {args.registry_dir} for {predictions.name}")
            card = register(model_dir, result["comparison"]["gate"], paths, args.registry_dir)
            LOGGER.info("Model %s: %s", card["model_id"], card["status"])
    except Exception as exc:
        LOGGER.error("Evaluation failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
