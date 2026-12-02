"""Every repo module the API loads at runtime is in the coverage critical path (CRITICAL_PATH in
.github/scripts/summarize_coverage.py), so new runtime code is measured against the headline floor."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]

# A fresh interpreter, so only what the app imports is loaded: the API, then the modules it imports lazily.
LOAD = """
import json, sys
import backend.app.main
from backend.app.coaching import _package_paths
_package_paths()
import form_analysis.session_analysis, form_analysis.references, form_analysis.session_data
import form_analysis.exercise_model, form_analysis.exercise_registry, form_analysis.llm_feedback
print(json.dumps([getattr(module, "__file__", None) for module in list(sys.modules.values())]))
"""


def _summarize_coverage():
    path = ROOT / ".github/scripts/summarize_coverage.py"
    spec = importlib.util.spec_from_file_location("summarize_coverage", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_runtime_modules_are_on_the_critical_path():
    output = subprocess.run([sys.executable, "-c", LOAD], cwd=ROOT, check=True, capture_output=True, text=True)
    loaded = set()
    for name in json.loads(output.stdout.strip().splitlines()[-1]):
        path = Path(name).resolve() if name else None
        if path and path.is_relative_to(ROOT) and "site-packages" not in path.parts:
            loaded.add(path.relative_to(ROOT).as_posix())
    assert any(name.startswith("form-analysis-model/") for name in loaded)
    missing = sorted(name for name in loaded if not _summarize_coverage().critical(name))
    assert not missing, f"add these to CRITICAL_PATH: {missing}"
