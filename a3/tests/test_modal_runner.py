"""Register the real Modal function without authentication or cloud compute."""

from contextlib import nullcontext, redirect_stdout
import importlib.util
import io
from pathlib import Path
import unittest
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@unittest.skipUnless(importlib.util.find_spec("modal"), "optional Modal client is not installed")
class ModalRunnerTests(unittest.TestCase):
    def test_function_registration_without_launching_compute(self):
        import modal
        spec = importlib.util.spec_from_file_location("a3_modal_runner", ROOT / "modal_runner.py")
        backend = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(backend)
        plan = dict(run_id="registration-test", experiment="part4", variant="baseline", module="scripts.part4",
                    args=["--smoke-test"], gpu="L4", timeout=1800, target="modal")
        with patch.object(modal.App, "run", return_value=nullcontext()) as app_run, \
             patch.object(modal.Function, "remote", return_value="/vol/outputs/registration-test") as remote, \
             redirect_stdout(io.StringIO()):
            backend.launch(plan)
        app_run.assert_called_once()
        remote.assert_called_once_with(plan)

    def test_shared_pipeline_uses_one_source_and_all_presets(self):
        spec = importlib.util.spec_from_file_location("a3_pipeline", ROOT / "nanochat_modal.py")
        pipeline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pipeline)
        self.assertEqual(pipeline.NANOCHAT_LOCAL_DIR.resolve(), (ROOT / "nanochat").resolve())
        with patch.object(pipeline, "_setup_cache"), patch.object(pipeline, "_torchrun") as train, \
             patch.object(pipeline.volume, "commit"), redirect_stdout(io.StringIO()):
            for variant, flags in pipeline.VARIANTS.items():
                pipeline.stage_pretrain.local(variant=variant, seed=7)
                arguments = train.call_args.args[1]
                self.assertTrue(set(flags).issubset(arguments))
                self.assertIn(f"--model-tag={variant}-d12-s7", arguments)
                self.assertIn("--seed=7", arguments)
        with patch.object(pipeline.subprocess, "run") as command, redirect_stdout(io.StringIO()):
            pipeline._torchrun("scripts.base_train", ["--peri-ln", "--rope-pattern=RRRN"], nproc=1)
        self.assertEqual(command.call_args.args[0], ["uv", "run", "torchrun", "--standalone",
                         "--nproc_per_node=1", "-m", "scripts.base_train", "--peri-ln", "--rope-pattern=RRRN"])


if __name__ == "__main__":
    unittest.main()
