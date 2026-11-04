"""Register the real Modal function without authentication or cloud compute."""

from contextlib import nullcontext, redirect_stdout
import importlib.util
import io
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("modal"), "optional Modal client is not installed")
class ModalRunnerTests(unittest.TestCase):
    def test_function_registration_without_launching_compute(self):
        import modal
        spec = importlib.util.spec_from_file_location("a3_modal_runner", ROOT / "modal_runner.py")
        backend = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(backend)
        plan = dict(run_id="registration-test", patch="part4", module="scripts.part4",
                    args=["--smoke-test"], gpu="L4", timeout=1800, target="modal")
        with patch.object(modal.App, "run", return_value=nullcontext()) as app_run, \
             patch.object(modal.Function, "remote", return_value="/vol/outputs/registration-test") as remote, \
             redirect_stdout(io.StringIO()):
            backend.launch(plan)
        app_run.assert_called_once()
        remote.assert_called_once_with(plan)


if __name__ == "__main__":
    unittest.main()
