"""Train a sit-to-stand form model from the existing gold run.

With no options this builds the app's default model (artifacts/kinecal-v2):
5 form features, logistic regression, fitted on UI-PRMD labels plus KINECAL's
train-half reps as correct examples. Options change one choice at a time.
"""

import argparse
from datetime import datetime, timezone
import logging
from pathlib import Path

from form_analysis.paths import DEFAULT_MANIFEST, PACKAGE_ROOT, latest_gold_run
from form_analysis.data import MOVEMENT_REFERENCES
from form_analysis.estimators import MODEL_NAMES
from form_analysis.training import DEFAULT_RECIPE, FEATURE_SETS, train


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-run", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--seed", type=int, default=DEFAULT_RECIPE["seed"])
    parser.add_argument("--train-sources", nargs="+", default=list(DEFAULT_RECIPE["train_sources"]))
    parser.add_argument("--selection-source", default=DEFAULT_RECIPE["selection_source"])
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--synthetic", type=Path,
                        help="experimental opt-in synthetic fitting from data_pipeline/synthetic.py; default is real-only")
    parser.add_argument("--synthetic-weight", type=float,
                        help="share of the incorrect class's weight given to synthetic reps, 0-1 "
                             "(default: weighted like real reps)")
    parser.add_argument("--fit-assumed-normal", action=argparse.BooleanOptionalAction,
                        default=DEFAULT_RECIPE["fit_assumed_normal"],
                        help="fit train-pool assumed-normal reps (KINECAL) of --train-sources as correct "
                             "examples (default); --no-fit-assumed-normal keeps them evaluation-only")
    parser.add_argument("--model", choices=(*MODEL_NAMES, "auto"), default=DEFAULT_RECIPE["model_name"],
                        help="estimator to train (default logistic); auto picks the best CV score")
    parser.add_argument("--features", choices=FEATURE_SETS, default=DEFAULT_RECIPE["feature_set"],
                        help="form: the 5 form features (default); movement: those plus the 27 movement "
                             "measurements, which needs movement_features.parquet in the gold run")
    parser.add_argument("--movement-reference", choices=MOVEMENT_REFERENCES, default="person_relative",
                        help="with --features movement: use movement features as differences from each "
                             "person's reference reps (default) or as raw measurements")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if args.seed < 0:
            raise ValueError("seed must be nonnegative")
        gold = args.gold_run if args.gold_run is not None else latest_gold_run()
        output = args.output or PACKAGE_ROOT / "artifacts" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        report = train(gold, output, seed=args.seed, train_sources=tuple(args.train_sources),
                       selection_source=args.selection_source, manifest=args.manifest,
                       synthetic_path=args.synthetic, synthetic_weight=args.synthetic_weight,
                       fit_assumed_normal=args.fit_assumed_normal,
                       model_name=None if args.model == "auto" else args.model,
                       movement_reference=args.movement_reference, feature_set=args.features)
        logging.info("Selected %s; model and report: %s", report["selected_model"], output)
    except (ValueError, OSError, KeyError) as error:
        logging.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
