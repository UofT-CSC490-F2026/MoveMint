"""Train and check a separate form model for shoulder or side-leg abduction on a laptop.

    python form-analysis-model/train_exercise.py --exercise shoulder_abduction \
        --gold data/gold/<exercise gold run> --synthetic data/synthetic/shoulder-abduction.parquet \
        --output form-analysis-model/artifacts/shoulder-abduction-v1

See form_analysis/exercise_training.py for what is fitted and written. Cloud training
(`workflow prepare training --exercise shoulder_abduction`) runs the same code.
"""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.exercise_model import RECIPES  # noqa: E402
from form_analysis.exercise_training import sha256, train  # noqa: E402,F401  (sha256: used by tests)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exercise", choices=tuple(RECIPES), default="shoulder_abduction")
    parser.add_argument("--gold", required=True)
    parser.add_argument("--synthetic", help="Synthetic reps parquet (synthetic_arm or synthetic_leg); omit for real-only")
    parser.add_argument("--synthetic-weight", type=float)
    parser.add_argument("--seed", type=int, default=490)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        train(args.gold, args.output, exercise_id=args.exercise, synthetic=args.synthetic,
              synthetic_weight=args.synthetic_weight, seed=args.seed)
    except FileExistsError as error:
        parser.error(str(error))
    print((Path(args.output) / "report.md").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
