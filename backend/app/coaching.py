"""Load the shared assessment service once, with optional coaching dependencies."""

import logging
from pathlib import Path
import sys


def _package_paths():
    package = Path(__file__).resolve().parents[2] / "form-analysis-model"
    heuristics = package.parent / "form-analysis-heuristic"
    if str(heuristics) not in sys.path:
        sys.path.insert(0, str(heuristics))
    if str(package) not in sys.path:
        sys.path.insert(0, str(package))


def baseline_optional(exercise_id):
    """Geometric sit-to-stand checks can run without person-relative references."""
    if exercise_id != "sit_to_stand":
        return False
    _package_paths()
    from form_analysis.runtime_config import feedback_settings
    return str(feedback_settings().get("FORM_FEEDBACK_MODE", "llm")).strip().lower() == "heuristic"


def load_analysis(model_path=None):
    _package_paths()
    try:
        from form_analysis.session_analysis import SessionAnalysis
        return SessionAnalysis(**({"model_path": Path(model_path)} if model_path else {}))
    except ImportError:
        logging.getLogger(__name__).warning("Form analysis dependencies are unavailable")
        return None
