"""Generate natural-language feedback from a saved prediction JSON."""

import argparse
import json
import logging
from pathlib import Path

from form_analysis.llm_feedback import DEFAULT_ENV, FeedbackConfig, FeedbackError, collect_findings, generate_feedback


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Prediction JSON from predict.py")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--dry-run", action="store_true", help="Preview selected findings without an API request")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        prediction = json.loads(args.input.read_text(encoding="utf-8-sig"))
        if args.dry_run:
            result = {"status": "preview", "findings": collect_findings(prediction)}
        else:
            result = generate_feedback(prediction, FeedbackConfig.load(args.env_file))
        print(json.dumps(result, indent=2, allow_nan=False))
    except (FeedbackError, OSError, ValueError, TypeError, KeyError) as error:
        logging.error("%s", error)
        return 1
    except ImportError:
        logging.error("Install optional feedback dependencies: pip install -r form-analysis-model/requirements-llm.txt")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
