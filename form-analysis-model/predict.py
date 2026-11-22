"""Score one gold-feature rep against three separate calibration reps from JSON."""

import argparse
import json
import logging
from pathlib import Path

import joblib

from form_analysis.model import FormModel
from form_analysis.joint_flags import DEFAULT_JOINT_FLAG_THRESHOLD


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path, help="Trusted local model.joblib")
    parser.add_argument("--input", required=True, type=Path, help="JSON containing rep and calibration")
    parser.add_argument("--joint-flag-threshold", type=float, default=DEFAULT_JOINT_FLAG_THRESHOLD,
                        help="Flag adverse feature contributions strictly above this log-odds value (default: 0.5)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        model = joblib.load(args.model)
        if not isinstance(model, FormModel) or model.feature_set_version != "fs_v1":
            raise ValueError("unsupported model artifact")
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        result = model.predict(payload["rep"], payload["calibration"],
                               joint_flag_threshold=args.joint_flag_threshold)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError) as error:
        logging.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
