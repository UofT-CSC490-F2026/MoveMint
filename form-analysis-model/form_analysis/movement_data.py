"""Build movement sidecars while preserving frozen gold labels and splits."""

import argparse
from collections.abc import Sequence
import logging
from pathlib import Path
import shutil

import pyarrow.parquet as pq

from data_pipeline.shared.movement_features import VERSION, measure_silver

from .data import load_gold
from .paths import ROOT, latest_gold_run
from .storage import sha256, write_json

FROZEN_TABLES = ("rep_features.parquet", "participant_splits.parquet", "rep_baselines.parquet")


def build(gold: Path, silver: Path, output: Path) -> int:
    """Write one immutable sidecar run and return the number of measured reps."""
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")
    frozen = load_gold(gold)
    table, paths = measure_silver(silver, zip(frozen.recording_id, frozen.rep_index))
    output.mkdir(parents=True)
    for name in FROZEN_TABLES:
        shutil.copyfile(gold / name, output / name)
    pq.write_table(table, output / "movement_features.parquet")
    write_json(output / "movement-provenance.json", {
        "version": VERSION, "gold": str(gold.resolve()),
        "inputs": [{"path": str(path.resolve()), "sha256": sha256(path)} for path in paths],
    })
    return table.num_rows


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold-run", type=Path)
    parser.add_argument("--silver", type=Path, default=ROOT / "data/sample-clean-data")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        gold = args.gold_run if args.gold_run is not None else latest_gold_run()
        count = build(gold, args.silver, args.output)
    except (ValueError, OSError, KeyError, TypeError) as error:
        logging.error("%s", error)
        return 1
    print(f"Wrote {count} movement feature rows to {args.output}")
    return 0
