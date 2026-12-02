"""Filesystem defaults for the repository-local commands."""

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
ROOT = PACKAGE_ROOT.parent
# Logistic model on the 5 form features plus how far stance width and wrist position
# moved from the person's reference reps, fitted with KINECAL reps as correct examples and
# synthetic faults as incorrect ones; see README. kinecal-v3 is the 5-feature version,
# kinecal-v2 the 5-feature version without synthetic faults.
DEFAULT_MODEL_PATH = PACKAGE_ROOT / "artifacts/kinecal-v4/model.joblib"
# Training-pool synthetic faults from data_pipeline/synthetic.py, used by the default recipe.
DEFAULT_SYNTHETIC_PATH = PACKAGE_ROOT / "data/synthetic-train-pool.parquet"
# replay.py scores with the app's sit-to-stand model unless --model is given.
DEFAULT_REPLAY_MODEL_PATH = DEFAULT_MODEL_PATH
DEFAULT_MANIFEST = ROOT / "data/sample-raw-data/manifests/youtube.json"


def latest_gold_run() -> Path:
    """Resolve LATEST only when a command needs the default dataset."""
    directory = ROOT / "data/gold"
    return directory / (directory / "LATEST").read_text(encoding="utf-8").strip()
