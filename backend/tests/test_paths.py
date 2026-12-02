"""The paths in core/paths.py point at folders and files that exist (they would move silently otherwise)."""

import pytest

from backend.app.core import paths


@pytest.mark.parametrize("path", [
    paths.ALEMBIC_INI,
    paths.EXERCISES_DIR,
    paths.FORM_ANALYSIS_MODEL_DIR,
    paths.FORM_ANALYSIS_HEURISTIC_DIR,
])
def test_path_exists(path):
    assert path.exists(), path


def test_backend_dir_is_the_backend_package():
    assert (paths.BACKEND_DIR / "app" / "main.py").is_file()
    assert paths.DEV_KEYS_DIR.parent == paths.BACKEND_DIR
