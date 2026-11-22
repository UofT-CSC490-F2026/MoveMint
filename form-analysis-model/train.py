"""Train a sit-to-stand research candidate from the existing gold run."""

import argparse
from datetime import datetime, timezone
import logging
from pathlib import Path

from form_analysis.data import ROOT
from form_analysis.training import train


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-run", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--train-sources", nargs="+", default=["ui_prmd"])
    parser.add_argument("--selection-source", default="ui_prmd")
    parser.add_argument("--manifest", type=Path, default=ROOT / "a2/data/sample-raw-data/manifests/youtube.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        if args.seed < 0:
            raise ValueError("seed must be nonnegative")
        gold = args.gold_run
        if gold is None:
            base = ROOT / "a2/data/gold"
            gold = base / (base / "LATEST").read_text(encoding="utf-8").strip()
        output = args.output or Path(__file__).parent / "artifacts" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        report = train(gold, output, seed=args.seed, train_sources=tuple(args.train_sources),
                       selection_source=args.selection_source, manifest=args.manifest)
        logging.info("Selected %s; model and report: %s", report["selected_model"], output)
    except (ValueError, OSError, KeyError) as error:
        logging.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
