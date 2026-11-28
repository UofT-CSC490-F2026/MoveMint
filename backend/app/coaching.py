"""Load the shared assessment service once, with optional coaching dependencies."""

import logging
from pathlib import Path
import sys


def load_analysis(model_path=None):
    package = Path(__file__).resolve().parents[2] / "form-analysis-model"
    heuristics = package.parent / "form-analysis-heuristic"
    if str(heuristics) not in sys.path:
        sys.path.insert(0, str(heuristics))
    if str(package) not in sys.path:
        sys.path.insert(0, str(package))
    try:
        from form_analysis.session_analysis import SessionAnalysis
        return SessionAnalysis(**({"model_path": Path(model_path)} if model_path else {}))
    except ImportError:
        logging.getLogger(__name__).warning("Form analysis dependencies are unavailable")
        return None
