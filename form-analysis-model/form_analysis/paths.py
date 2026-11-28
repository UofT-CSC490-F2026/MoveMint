"""Filesystem defaults for the repository-local commands."""

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
ROOT = PACKAGE_ROOT.parent
# Five-feature logistic model fitted with KINECAL reps as correct examples; see README.
DEFAULT_MODEL_PATH = PACKAGE_ROOT / "artifacts/kinecal-v2/model.joblib"
DEFAULT_REPLAY_MODEL_PATH = PACKAGE_ROOT / "artifacts/movement-v2-final/model.joblib"
DEFAULT_MANIFEST = ROOT / "a2/data/sample-raw-data/manifests/youtube.json"


def latest_gold_run() -> Path:
    """Resolve LATEST only when a command needs the default dataset."""
    directory = ROOT / "a2/data/gold"
    return directory / (directory / "LATEST").read_text(encoding="utf-8").strip()
