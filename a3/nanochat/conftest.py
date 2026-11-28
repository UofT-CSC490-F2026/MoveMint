"""
Pytest setup for a3 tests, so the tests need no environment variables on any OS.

Puts a3/ (run.py, variants.py, ...) and a3/nanochat/ (the nanochat and tasks
packages) on the import path, and turns off torch.compile, which the CPU tests
do not need and which does not work on every platform.
"""
import os
import sys
from pathlib import Path

A3 = Path(__file__).resolve().parents[1]
for path in (A3, A3 / "nanochat"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
os.environ.setdefault("TORCH_COMPILE_DISABLE", "1")
