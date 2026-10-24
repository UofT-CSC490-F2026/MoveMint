"""Evaluate a saved predictions run, compare it with the frozen baseline, and register the model.

Works only from the predictions Parquet written by ``a2.models.train`` plus the labels in
its gold run (and the training report, for the selected combo and experiment), so it never
refits a model and can't touch test participants. For each model x feature-set combo it
reports CV metrics per source with participant-bootstrap intervals and Brier scores, the test
checks, and a threshold sweep for the selected combo. The selected combo is compared with the
baseline's selected combo on the CV participants both runs scored and checked against a
simple acceptance gate. ``--register`` records the gate on the model ``train.py`` saved for
these predictions and, on PASS, makes it the registry's LATEST.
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
from .registry import REGISTRY_DIR, find_by_predictions, read_card, register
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


def _mean_ba(frame):
    per_participant = [participant_metrics(g["y"], g["predicted_proba_correct"], g["predicted_correct"])
                       for _, g in frame.groupby("participant_id")]
    ba = [m["balanced_accuracy"] for m in per_participant if m["balanced_accuracy"] is not None]
    return float(np.mean(ba)) if ba else None


def threshold_sweep(cv, test, headline_source=None):
    """What moving the threshold would do, per source. Read-only: never picks a threshold.

    Per threshold: CV balanced accuracy and missed-incorrect rate on the headline source (all CV
    participants when None), pooled CV detection / false-alarm rates for every other CV source,
    and the false-alarm rate of each single-class test set. Picking a threshold from the test
    columns would leak test data.
    """
    single_class = {d: g for d, g in test.groupby("source_dataset") if g["y"].nunique() == 1}
    headline = cv if headline_source is None else cv[cv["source_dataset"] == headline_source]
    others = {d: g for d, g in cv.groupby("source_dataset") if d != headline_source} if headline_source else {}
    rows = []
    for threshold in THRESHOLDS:
        moved = headline.assign(predicted_correct=headline["predicted_proba_correct"] >= threshold)
        incorrect = moved[moved["y"] == 0]
        row = {"threshold": threshold,
               "cv_balanced_accuracy": _mean_ba(moved),
               "cv_missed_incorrect_rate": float(incorrect["predicted_correct"].mean()) if len(incorrect) else None,
               "cv_other_sources": {}, "test_false_alarm_rate": {}}
        for dataset, group in others.items():
            flagged = group["predicted_proba_correct"] < threshold
            incorrect, correct = group["y"] == 0, group["y"] == 1
            row["cv_other_sources"][dataset] = {
                "detection_rate": float(flagged[incorrect].mean()) if incorrect.any() else None,
                "false_alarm_rate": float(flagged[correct].mean()) if correct.any() else None}
        for dataset, group in single_class.items():
            flagged = group["predicted_proba_correct"] < threshold
            row["test_false_alarm_rate"][dataset] = float(flagged.mean())
        rows.append(row)
    return rows


def evaluate_combo(frame, *, n_bootstrap, seed, headline_source=None):
    """Metrics for one combo. headline_source: the source training selected on (e.g. ui_prmd);
    its CV metrics get bootstrap intervals and lead the threshold sweep."""
    cv, test = frame[frame["eval_role"] == "cv_validation"], frame[frame["eval_role"] == "test"]
    model_name, feature_set = parse_run_id(frame["run_id"].iloc[0])
    cv_summary, cv_per_participant = summarise(cv)
    for name in METRICS:
        cv_summary[name]["ci95"] = bootstrap_mean([m[name] for m in cv_per_participant.values()],
                                                  n_bootstrap=n_bootstrap, seed=seed)
    cv_summary["brier"] = float(np.mean((cv["predicted_proba_correct"] - cv["y"]) ** 2))
    by_source = cv_by_source(cv, ai_generated_participants(cv)) if len(cv) else {}
    for source, entry in by_source.items():
        group = cv[cv["source_dataset"] == source.removesuffix("_excl_ai")]
        if source.endswith("_excl_ai"):
            group = group[~group["participant_id"].isin(ai_generated_participants(group))]
        _, per_participant = summarise(group)
        for name in METRICS:
            entry[name]["ci95"] = bootstrap_mean([m[name] for m in per_participant.values()],
                                                 n_bootstrap=n_bootstrap, seed=seed)
        entry["brier"] = float(np.mean((group["predicted_proba_correct"] - group["y"]) ** 2))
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
            "threshold_sweep": threshold_sweep(cv, test, headline_source)}


def training_report(predictions_path, reports_dir):
    """The JSON report train.py wrote with these predictions (same timestamp), or None."""
    report = Path(reports_dir) / f"{Path(predictions_path).stem}.json"
    return json.loads(report.read_text(encoding="utf-8")) if report.exists() else None


def selected_run_id(predictions_path, combos, reports_dir):
    """The combo train.py selected (from its report), else the best mean CV balanced accuracy."""
    report = training_report(predictions_path, reports_dir)
    if report is not None:
        return report["selected"]["run_id"]
    ranked = sorted(combos, key=lambda c: (-(c["cv"]["balanced_accuracy"]["mean"] or 0),
                                           c["cv"]["balanced_accuracy"]["std"] or 0))
    return ranked[0]["run_id"]


def _display(path):
    path = Path(path).resolve()
    return str(path.relative_to(PROJECT_ROOT)) if path.is_relative_to(PROJECT_ROOT) else str(path)


def evaluate_run(predictions_path, gold_base, *, reports_dir=REPORTS_DIR, n_bootstrap=1000, seed=490):
    frame = load_predictions(predictions_path, gold_base)
    report = training_report(predictions_path, reports_dir) or {}
    experiment = report.get("experiment") or {}
    headline = (experiment.get("selection") or {}).get("metric_source")
    cv_sources = set(frame.loc[frame["eval_role"] == "cv_validation", "source_dataset"])
    headline = headline if headline in cv_sources else None
    combos = [evaluate_combo(group, n_bootstrap=n_bootstrap, seed=seed, headline_source=headline)
              for _, group in frame.groupby("run_id", sort=True)]
    return {"predictions": _display(predictions_path), "gold_run_id": str(frame["gold_run_id"].iloc[0]),
            "feature_set_version": str(frame["feature_set_version"].iloc[0]),
            "split_version": str(frame["split_version"].iloc[0]),
            "experiment": experiment.get("name"), "headline_source": headline,
            "selection": report.get("selection"),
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


def _ba_cell(metric):
    ci = metric.get("ci95")
    return (f"{_fmt(metric['mean'])} ± {_fmt(metric['std'])}"
            + (f" [{_fmt(ci['low'])}, {_fmt(ci['high'])}]" if ci else ""))


def render_markdown(result):
    candidate, comparison = result["candidate"], result.get("comparison")
    headline = candidate.get("headline_source")
    lines = [f"# Evaluation {result['timestamp']}", "",
             f"Predictions: `{candidate['predictions']}` (gold `{candidate['gold_run_id']}`, "
             f"{candidate['feature_set_version']}, {candidate['split_version']})"]
    if candidate.get("experiment"):
        lines.append(f"Experiment: `{candidate['experiment']}`; headline CV source: `{headline or 'all participants'}`")
    if result.get("baseline"):
        lines.append(f"Baseline: `{result['baseline']['predictions']}`")
    lines += ["", f"Selected: **{candidate['selected_run_id']}**"]
    if result.get("registry"):
        lines.append(f"Saved model: `{result['registry']['model_id']}`, status **{result['registry']['status']}**")
    lines.append("")
    if comparison:
        gate, selected = comparison["gate"], comparison["selected"]
        lines += ["## Gate", "", f"**{'PASS' if gate['passed'] else 'FAIL'}** "
                  f"(CV balanced accuracy over the participants both runs scored may drop at most "
                  f"{gate['rules']['max_cv_balanced_accuracy_drop']}; no single-class test false-alarm rate may rise)", ""]
        lines += [f"- {reason}" for reason in gate["reasons"]]
        lines += [f"- Selected vs baseline selected: CV BA {selected['cv_balanced_accuracy_delta']:+.3f} over the "
                  f"{selected.get('shared_cv_participants', selected['paired_participants'])} CV participants both "
                  f"runs scored, {selected['participants_better']} participants better / "
                  f"{selected['participants_worse']} worse"]
        lines += [f"- {d} false-alarm rate {delta:+.3f}" for d, delta in selected["false_alarm_delta"].items()]
        lines.append("")
    groups = sorted({g for c in candidate["combos"] for g in c.get("cv_by_source", {})})
    if groups:
        lines += ["## CV by source", "",
                  "Out-of-fold predictions; incorrect is the positive class. BA = mean ± std over participants with "
                  "both labels [participant-bootstrap 95% interval]. Detection / FA = share of incorrect / correct "
                  "reps flagged, pooled over reps (the right read for sources with few reps per participant). "
                  "`_excl_ai` drops AI-generated videos.", ""]
        for g in groups:
            lines += [f"### {g}" + (" (headline)" if g == headline else ""), "",
                      "| Run | BA [95% CI] | ROC-AUC | Brier | Detection | False alarms |", "|---|---|---|---|---|---|"]
            for combo in candidate["combos"]:
                e = combo["cv_by_source"].get(g)
                if e is None:
                    continue
                lines.append(f"| {combo['run_id']} | {_ba_cell(e['balanced_accuracy'])} | "
                             f"{_fmt(e['roc_auc']['mean'])} | {_fmt(e.get('brier'))} | "
                             f"{_fmt(e['detection_rate'], 2)} ({e['n_incorrect']}) | "
                             f"{_fmt(e['false_alarm_rate'], 2)} ({e['n_correct']}) |")
            lines.append("")
    lines += ["## Test", "",
              "Participants never used for fitting, scored once. BA for sets with both labels; FA (share of "
              "correct reps flagged) for single-class sets, with per-video rates.", "",
              "| Run | Test | Per video |", "|---|---|---|"]
    for combo in candidate["combos"]:
        test, videos = [], []
        for dataset, entry in combo["test"].items():
            if "false_alarm_check" in entry:
                test.append(f"{dataset} FA {_fmt(entry['false_alarm_check']['false_alarm_rate'], 2)}")
                videos += [f"{pid.split(':')[-1]} {_fmt(rate, 2)}"
                           for pid, rate in entry.get("false_alarm_by_participant", {}).items()]
            else:
                test.append(f"{dataset} BA {_fmt(entry['balanced_accuracy']['mean'], 2)}")
        lines.append(f"| {combo['run_id']} | {'; '.join(test)} | {', '.join(videos)} |")
    lines += ["", "All CV participants pooled together (mixes sources; for reference only):", "",
              "| Run | CV BA [95% CI] | CV ROC-AUC | CV F1 incorrect | CV Brier |", "|---|---|---|---|---|"]
    for combo in candidate["combos"]:
        lines.append(f"| {combo['run_id']} | {_ba_cell(combo['cv']['balanced_accuracy'])} | "
                     f"{_fmt(combo['cv']['roc_auc']['mean'])} | {_fmt(combo['cv']['f1_incorrect']['mean'])} | "
                     f"{_fmt(combo['cv']['brier'])} |")
    selected = next(c for c in candidate["combos"] if c["run_id"] == candidate["selected_run_id"])
    datasets = sorted({d for row in selected["threshold_sweep"] for d in row["test_false_alarm_rate"]})
    others = sorted({d for row in selected["threshold_sweep"] for d in row.get("cv_other_sources", {})})
    label = headline or "all"
    lines += ["", f"## Threshold sweep ({selected['run_id']}, trained threshold {selected['threshold']})", "",
              "What would change if the threshold moved. Read-only: choosing a threshold from the test "
              "columns would leak test data.", "",
              "| Threshold | " + f"CV {label} BA | CV {label} missed incorrect | "
              + "".join(f"CV {d} detection | CV {d} FA | " for d in others)
              + " | ".join(f"Test {d} FA" for d in datasets) + " |",
              "|---|---|---|" + "---|---|" * len(others) + "---|" * len(datasets)]
    for row in selected["threshold_sweep"]:
        other = "".join(f"{_fmt(row['cv_other_sources'][d]['detection_rate'], 2)} | "
                        f"{_fmt(row['cv_other_sources'][d]['false_alarm_rate'], 2)} | " for d in others)
        lines.append(f"| {row['threshold']:.2f} | {_fmt(row['cv_balanced_accuracy'])} | "
                     f"{_fmt(row['cv_missed_incorrect_rate'])} | " + other
                     + " | ".join(_fmt(row["test_false_alarm_rate"][d], 2) for d in datasets) + " |")
    lines += ["", "## Caveats", "",
              "- Few CV participants: the bootstrap interval is wide and itself uncertain.",
              "- Senior CV rates rest on a handful of reps from 2 videos; one rep moves them a lot.",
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
        model_dir = find_by_predictions(predictions, args.registry_dir)
        if args.register:
            if "comparison" not in result:
                raise ValueError("--register needs the baseline comparison (drop --no-baseline)")
            if model_dir is None:
                raise ValueError(f"no saved model in {args.registry_dir} for {predictions.name}")
        if model_dir is not None:
            card = read_card(model_dir)
            status = (("registered" if result["comparison"]["gate"]["passed"] else "rejected")
                      if args.register else card["status"])
            result["registry"] = {"model_id": card["model_id"], "status": status}
        paths = write_outputs(result, args.evals_dir)
        for name, path in paths.items():
            LOGGER.info("Saved %s: %s", name, path)
        if "comparison" in result:
            gate = result["comparison"]["gate"]
            LOGGER.info("Gate %s%s", "PASS" if gate["passed"] else "FAIL",
                        "" if gate["passed"] else ": " + "; ".join(gate["reasons"]))
        if args.register:
            card = register(model_dir, result["comparison"]["gate"], paths, args.registry_dir)
            LOGGER.info("Model %s: %s", card["model_id"], card["status"])
    except Exception as exc:
        LOGGER.error("Evaluation failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
