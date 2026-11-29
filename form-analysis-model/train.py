"""Train a sit-to-stand form model from the existing gold run.

With no options this builds the app's default model (artifacts/kinecal-v4):
the 5 form features plus how far stance width and wrist position moved from the
person's reference reps, logistic regression, fitted on UI-PRMD labels, KINECAL's
train-half reps as correct examples and synthetic faults as incorrect examples
at 30% of the incorrect weight. The gold run needs movement_features.parquet
(build_movement_data.py). Options change one choice at a time.
"""

import argparse
import json
from datetime import datetime, timezone
import logging
from pathlib import Path

from form_analysis.paths import DEFAULT_MANIFEST, PACKAGE_ROOT, latest_gold_run
from form_analysis.data import MOVEMENT_REFERENCES
from form_analysis.estimators import MODEL_NAMES
from form_analysis.training import DEFAULT_RECIPE, FEATURE_SETS, train
from form_analysis.acceptance_gate import GateConfig


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-run", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--seed", type=int, default=DEFAULT_RECIPE["seed"])
    parser.add_argument("--train-sources", nargs="+", default=list(DEFAULT_RECIPE["train_sources"]))
    parser.add_argument("--selection-source", default=DEFAULT_RECIPE["selection_source"])
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--synthetic", type=Path, default=DEFAULT_RECIPE["synthetic_path"],
                        help="synthetic faults from data_pipeline/synthetic.py fitted as incorrect examples "
                             "(default: data/synthetic-train-pool.parquet)")
    parser.add_argument("--no-synthetic", dest="synthetic", action="store_const", const=None,
                        help="fit real reps only")
    parser.add_argument("--synthetic-weight", type=float, default=DEFAULT_RECIPE["synthetic_weight"],
                        help="share of the incorrect class's weight given to synthetic reps, 0-1 (default 0.3)")
    parser.add_argument("--fit-assumed-normal", action=argparse.BooleanOptionalAction,
                        default=DEFAULT_RECIPE["fit_assumed_normal"],
                        help="fit train-pool assumed-normal reps (KINECAL) of --train-sources as correct "
                             "examples (default); --no-fit-assumed-normal keeps them evaluation-only")
    parser.add_argument("--model", choices=(*MODEL_NAMES, "auto"), default=DEFAULT_RECIPE["model_name"],
                        help="estimator to train (default logistic); auto picks the best CV score")
    parser.add_argument("--features", choices=FEATURE_SETS, default=DEFAULT_RECIPE["feature_set"],
                        help="form_stance_arm: the 5 form features plus how far stance width and wrist "
                             "position moved from the reference reps (default); form: the 5 form "
                             "features only (kinecal-v3); movement: the 5 plus every movement "
                             "measurement. form_stance_arm and movement need "
                             "movement_features.parquet in the gold run")
    parser.add_argument("--movement-reference", choices=MOVEMENT_REFERENCES, default="person_relative",
                        help="with --features movement: use movement features as differences from each "
                             "person's reference reps (default) or as raw measurements; "
                             "form_stance_arm always uses the reference reps")
    parser.add_argument("--acceptance-gate", action=argparse.BooleanOptionalAction, default=False,
                        help="opt in to experimental range/distance referrals (default disabled)")
    parser.add_argument("--gate-features", nargs="+", help="optional subset of classifier inputs; default: every classifier input")
    parser.add_argument("--gate-noise-floors", type=Path, help="JSON object mapping features to positive measurement tolerances in feature units")
    parser.add_argument("--gate-neighbours", type=int, default=2,
                        help="number of distinct good-reference participants required nearby")
    parser.add_argument("--gate-range-margin", type=float, default=0.5,
                        help="expand good-feature 1st/99th percentiles by this many IQRs")
    parser.add_argument("--gate-distance-quantile", type=float, default=0.95,
                        help="quantile of training-only leave-participant-out good distances")
    parser.add_argument("--gate-distance-margin", type=float, default=1.25)
    parser.add_argument("--gate-minimum-coverage", type=float, default=0.8)
    parser.add_argument("--gate-include-assumed-normal", action="store_true",
                        help="also allow fitted cohort-assumed-normal reps as gate references")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if args.seed < 0:
            raise ValueError("seed must be nonnegative")
        floors = dict(GateConfig().noise_floors)
        if args.gate_noise_floors is not None:
            floors.update(json.loads(args.gate_noise_floors.read_text(encoding="utf-8")))
        gate_config = (GateConfig(features=None if args.gate_features is None else tuple(args.gate_features),
                                  noise_floors=tuple(floors.items()),
                                  neighbours=args.gate_neighbours, range_margin=args.gate_range_margin,
                                  distance_quantile=args.gate_distance_quantile,
                                  distance_margin=args.gate_distance_margin,
                                  minimum_coverage=args.gate_minimum_coverage,
                                  include_assumed_normal=args.gate_include_assumed_normal)
                       if args.acceptance_gate else None)
        if args.synthetic is None:
            args.synthetic_weight = None
        gold = args.gold_run if args.gold_run is not None else latest_gold_run()
        output = args.output or PACKAGE_ROOT / "artifacts" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        report = train(gold, output, seed=args.seed, train_sources=tuple(args.train_sources),
                       selection_source=args.selection_source, manifest=args.manifest,
                       synthetic_path=args.synthetic, synthetic_weight=args.synthetic_weight,
                       fit_assumed_normal=args.fit_assumed_normal,
                       model_name=None if args.model == "auto" else args.model,
                       movement_reference=args.movement_reference, feature_set=args.features,
                       gate_config=gate_config)
        logging.info("Selected %s; model and report: %s", report["selected_model"], output)
    except (ValueError, OSError, KeyError) as error:
        logging.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
