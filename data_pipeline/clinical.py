"""Clean a clinical dataset into validated canonical Parquet tables."""

import argparse
import logging
from pathlib import Path

from .shared.config import LOCAL_CONFIG, PipelineConfig


LOGGER = logging.getLogger("movemint.pipeline")


def run_pipeline(config: PipelineConfig, *, exercise="sit_to_stand"):
    """Write validated tables under the configured output URI / dataset_name."""
    from .adapters.ui_prmd import UIPRMDMapper

    options = {} if exercise == "sit_to_stand" else {"exercise_id": exercise}
    mapper = UIPRMDMapper(config.input_uri, source_unit=config.source_unit,
                         sample_rate_hz=config.sample_rate_hz, segmented=config.segmented, **options)
    LOGGER.info("Mapping %s %s", mapper.dataset_name, exercise)
    paths = mapper.write_parquet(config=config)
    for name, path in paths.items():
        LOGGER.info("Saved %s: %s", name, path)
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description="Convert UI-PRMD Kinect exercises to validated Parquet.")
    parser.add_argument("--exercise", choices=("sit_to_stand", "standing_straight_leg_raise", "shoulder_abduction"),
                        default="sit_to_stand")
    parser.add_argument("input_path", nargs="?",
                        help="Dataset directory or URI; overrides configured input (relative to repository root)")
    parser.add_argument("--output", help="Output base directory or URI; appends exercise-specific dataset folder")
    parser.add_argument("--dataset", choices=("ui-prmd",), default="ui-prmd",
                        help="Source adapter (currently only UI-PRMD is supported)")
    parser.add_argument("--source-unit", choices=("m", "cm", "mm"))
    parser.add_argument("--sample-rate-hz", type=float)
    parser.add_argument("--segmented", action=argparse.BooleanOptionalAction, default=None,
                        help="Select segmented episodes or full recordings")
    parser.add_argument("--config", type=Path, default=LOCAL_CONFIG,
                        help="Settings file (defaults to data_pipeline/envs/.env.configs.local)")
    parser.add_argument("--env-only", action="store_true",
                        help="Read settings only from process environment variables")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        overrides = {
            "PIPELINE_INPUT_URI": args.input_path,
            "PIPELINE_OUTPUT_URI": args.output,
            "PIPELINE_SOURCE_UNIT": args.source_unit,
            "PIPELINE_SAMPLE_RATE_HZ": args.sample_rate_hz,
            "PIPELINE_SEGMENTED": None if args.segmented is None else str(args.segmented).lower(),
        }
        config = PipelineConfig.load(None if args.env_only else args.config,
                                     overrides={key: str(value) for key, value in overrides.items()
                                                if value is not None})
        run_pipeline(config, exercise=args.exercise)
    except Exception as exc:
        LOGGER.error("Pipeline failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
