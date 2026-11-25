"""Check whether joint flags name the fault injected into synthetic reps.

Every person's synthetic reps are scored by a basic logistic model fitted without
that person. It uses the current five form features and separate pace rule.
Only real form labels train these models unless --train-synthetic is given;
assumed-normal source reps never become supervised form labels.
Writes per-rep results and a Markdown summary.

    python form-analysis-model/check_flags.py --synthetic a2/data/synthetic/all.parquet
"""

import argparse
from pathlib import Path

import pandas as pd

from form_analysis.data import ROOT, load_gold, prepare_references
from form_analysis.contracts import FORM_FEATURES, FORM_INPUT_VERSION
from form_analysis.model import FormModel, fit_estimator
from form_analysis.synthetic import (
    flag_summary, load_synthetic, score_flags, with_real_baselines,
)
from form_analysis.training import eligible_rows, fitting_rows


def _markdown_table(table: pd.DataFrame) -> str:
    """Render the diagnostic's scalar columns without an optional tabulate dependency."""
    def cell(value):
        return f"{value:.2f}" if isinstance(value, float) else str(value)
    lines = ["| " + " | ".join(table.columns) + " |", "|" + "---|" * len(table.columns)]
    lines.extend("| " + " | ".join(cell(value) for value in row) + " |"
                 for row in table.itertuples(index=False, name=None))
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--gold-run", type=Path)
    parser.add_argument("--synthetic", type=Path, required=True)
    parser.add_argument("--train-synthetic", type=Path,
                        help="also fit on these synthetic reps (training-fold people only)")
    parser.add_argument("--synthetic-weight", type=float,
                        help="share of the incorrect class's weight for --train-synthetic reps")
    parser.add_argument("--output", type=Path, required=True, help="directory for results")
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--train-sources", nargs="+", default=["ui_prmd"])
    parser.add_argument("--manifest", type=Path, default=ROOT / "a2/data/sample-raw-data/manifests/youtube.json")
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error(f"{args.output}: refusing to overwrite")
    if args.synthetic_weight is not None and args.train_synthetic is None:
        parser.error("--synthetic-weight requires --train-synthetic")
    gold = args.gold_run
    if gold is None:
        base = ROOT / "a2/data/gold"
        gold = base / (base / "LATEST").read_text(encoding="utf-8").strip()

    rows, calibration = prepare_references(eligible_rows(load_gold(gold), args.manifest)[0])
    pool = rows[(rows.split_role == "train_pool") & rows.source_dataset.isin(args.train_sources)]
    synthetic = with_real_baselines(load_synthetic(args.synthetic), calibration)
    extra = (with_real_baselines(load_synthetic(args.train_synthetic), calibration)
             if args.train_synthetic else synthetic.iloc[0:0])
    scored = []
    for person, group in synthetic.groupby("participant_id"):
        fitting = fitting_rows(pool[pool.participant_id != person], tuple(args.train_sources), extra)
        options = {} if args.synthetic_weight is None else {"synthetic_weight": args.synthetic_weight}
        model = FormModel("logistic", fit_estimator("logistic", fitting, args.seed, features=FORM_FEATURES, **options),
                          input_features=FORM_FEATURES, model_input_version=FORM_INPUT_VERSION,
                          pace_checks_enabled=True)
        scored.append(score_flags(model, group, calibration[calibration.participant_id == person]))
    scored = pd.concat(scored, ignore_index=True)

    args.output.mkdir(parents=True)
    scored.to_csv(args.output / "flag-check.csv", index=False)
    lines = [f"# Joint-flag check on synthetic faults", "",
             f"Gold: `{Path(gold).name}`. Synthetic: `{args.synthetic.name}`"
             + (f", trained with `{args.train_synthetic.name}` (synthetic weight {args.synthetic_weight or 'default'})"
                if args.train_synthetic else ", real-only training")
             + f". Seed {args.seed}.", "",
             "Basic logistic diagnostic with duration excluded from form training and a separate pace rule. "
             "Detection and flag matching measure the classifier alone; review, movement-check, pace-check "
             "and coaching rates also expose the rule-based feedback path. "
             "Assumed-normal source reps are cohort assumptions, not reviewed form labels.", ""]
    for by in (("synthetic_fault",), ("source_dataset", "synthetic_fault")):
        table = flag_summary(scored, by)
        lines += [_markdown_table(table), ""]
    (args.output / "flag-check.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
