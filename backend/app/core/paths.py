"""Every folder and file the backend finds by location, worked out in one place.

The API image keeps the repo layout (infra/containers/api/Dockerfile copies backend/, exercises/ and the
form-analysis folders under one root), so the same paths work locally and in the image.
"""

from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]  # backend/app/core/paths.py -> backend/
REPO_ROOT = BACKEND_DIR.parent

ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
DEV_KEYS_DIR = BACKEND_DIR / ".dev-keys"  # local sign-in keys (dev_auth); created on first use
EXERCISES_DIR = REPO_ROOT / "exercises"  # the EXERCISES_DIR environment variable overrides it (exercises.py)
FORM_ANALYSIS_MODEL_DIR = REPO_ROOT / "form-analysis-model"
FORM_ANALYSIS_HEURISTIC_DIR = REPO_ROOT / "form-analysis-heuristic"
