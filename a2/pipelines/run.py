"""Local pipeline entry point, reusable by a future infrastructure job runner."""

import argparse
from datetime import datetime, timezone
import logging
from pathlib import Path
import posixpath
import re
import uuid

from .config import LOCAL_CONFIG, PipelineConfig


LOGGER = logging.getLogger("movemint.pipeline")


def run_pipeline(config: PipelineConfig, *, run_id=None):
    """Write a validated run through the existing generic storage interface."""
    run_id = run_id or f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", run_id):
        raise ValueError("Run ID must contain 1-128 letters, numbers, '_' or '-', starting with a letter or number")
    from .dataset_mapper import UIPRMDMapper

    output = (posixpath.join(config.output_uri, run_id) if "://" in config.output_uri
              else str(Path(config.output_uri) / run_id))
    mapper = UIPRMDMapper(config.input_uri, source_unit=config.source_unit,
                         sample_rate_hz=config.sample_rate_hz, segmented=config.segmented)
    LOGGER.info("Mapping UI-PRMD sit-to-stand; run=%s", run_id)
    paths = mapper.write_parquet(output)
    for name, path in paths.items():
        LOGGER.info("Saved %s: %s", name, path)
    return paths


def main(argv=None):
    parser = argparse.ArgumentParser(description="Convert UI-PRMD sit-to-stand to validated Parquet.")
    parser.add_argument("--config", type=Path, default=LOCAL_CONFIG,
                        help="Settings file (defaults to a2/envs/.env.configs.local)")
    parser.add_argument("--env-only", action="store_true",
                        help="Read settings only from process environment variables")
    parser.add_argument("--run-id", help="Optional unique output subdirectory name")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        config = PipelineConfig.load(None if args.env_only else args.config)
        run_pipeline(config, run_id=args.run_id)
    except Exception as exc:
        LOGGER.error("Pipeline failed (%s): %s", type(exc).__name__, exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
