"""Load the shared assessment service once, with optional coaching dependencies."""

import logging
from pathlib import Path
import sys

from .core.paths import FORM_ANALYSIS_HEURISTIC_DIR, FORM_ANALYSIS_MODEL_DIR


def _package_paths():
    for folder in (FORM_ANALYSIS_HEURISTIC_DIR, FORM_ANALYSIS_MODEL_DIR):  # the model folder ends up first
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))


def load_analysis(model_path=None):
    _package_paths()
    try:
        from form_analysis.session_analysis import SessionAnalysis
        return SessionAnalysis(**({"model_path": Path(model_path)} if model_path else {}))
    except ImportError:
        logging.getLogger(__name__).warning("Form analysis dependencies are unavailable")
        return None
