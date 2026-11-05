"""Register the real Modal function without authentication or cloud compute."""

from contextlib import nullcontext, redirect_stdout
import importlib.util
import io
from pathlib import Path
import unittest
import sys
import tempfile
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
             patch.object(pipeline, "_recorded_torchrun") as recorded, \
             patch.object(pipeline.Path, "exists", return_value=False), \
             patch.object(pipeline.volume, "commit"), redirect_stdout(io.StringIO()):
            for variant, flags in pipeline.VARIANTS.items():
                pipeline.stage_pretrain.local(variant=variant, seed=7)
                arguments = (recorded if variant == "final" else train).call_args.args[1]
                self.assertTrue(set(flags).issubset(arguments))
                self.assertIn(f"--model-tag={variant}-d12-s7", arguments)
                self.assertIn("--seed=7", arguments)
        with patch.object(pipeline.subprocess, "run") as command, redirect_stdout(io.StringIO()):
            pipeline._torchrun("scripts.base_train", ["--peri-ln", "--rope-pattern=RRRN"], nproc=1)
        self.assertEqual(command.call_args.args[0], ["uv", "run", "torchrun", "--standalone",
                         "--nproc_per_node=1", "-m", "--", "scripts.base_train", "--peri-ln", "--rope-pattern=RRRN"])

    def test_torchrun_parser_preserves_model_run_flag(self):
        from torch.distributed.run import parse_args
        parsed = parse_args(["--standalone", "--nproc_per_node=1", "-m", "--",
                             "scripts.base_train", "--run=final-d8-s42", "--depth=8"])
        self.assertEqual(parsed.training_script, "scripts.base_train")
        self.assertEqual(parsed.training_script_args, ["--run=final-d8-s42", "--depth=8"])

    def test_d20_uses_eight_workers_and_defers_validation(self):
        spec = importlib.util.spec_from_file_location("a3_pipeline_d20", ROOT / "nanochat_modal.py")
        pipeline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pipeline)
        with patch.object(pipeline, "_setup_cache"), \
             patch.object(pipeline.Path, "exists", return_value=False), \
             patch.object(pipeline, "_recorded_torchrun") as launch, \
             patch.object(pipeline.volume, "commit"), redirect_stdout(io.StringIO()):
            pipeline._pretrain_run("final", 42, 20, 32, 8, defer_validation=True)
        args = launch.call_args.args[1]
        self.assertEqual(launch.call_args.kwargs["nproc"], 8)
        self.assertIn("--eval-every=-1", args)
        self.assertIn("--core-metric-every=-1", args)
        self.assertIn("--sample-every=-1", args)
        self.assertIn("--peri-ln", args)
        self.assertIn("--rope-pattern=RRRN", args)
        self.assertNotIn("--no-qk-norm", args)
        self.assertLess(pipeline.D20_TIMEOUT_SEC * pipeline.D20_GPU_RATE, 80)

    def test_final_preset_keeps_qk_norm_and_prevents_checkpoint_overwrite(self):
        spec = importlib.util.spec_from_file_location("a3_pipeline_final", ROOT / "nanochat_modal.py")
        pipeline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pipeline)
        self.assertEqual(pipeline.VARIANTS["final"], ["--peri-ln", "--rope-pattern=RRRN"])
        self.assertEqual(pipeline.GPU_PRETRAIN, "H100:1")
        self.assertEqual(pipeline.NUM_SHARDS, 150)
        with patch.object(pipeline, "_setup_cache"), \
             patch.object(pipeline.Path, "exists", return_value=True), \
             patch.object(pipeline, "_recorded_torchrun") as launch:
            with self.assertRaisesRegex(FileExistsError, "Refusing to overwrite"):
                pipeline.stage_pretrain.local(variant="final", depth=8)
        launch.assert_not_called()

    def test_data_stage_rejects_silent_download_failures(self):
        spec = importlib.util.spec_from_file_location("a3_pipeline_data", ROOT / "nanochat_modal.py")
        pipeline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pipeline)
        with patch.object(pipeline, "_setup_cache"), patch.object(pipeline, "_python"), \
             patch.object(pipeline.Path, "is_file", return_value=False), \
             patch.object(pipeline.volume, "commit") as commit:
            with self.assertRaisesRegex(RuntimeError, "every required shard"):
                pipeline.stage_data.local(num_shards=2)
        commit.assert_not_called()

    def test_part5_sequence_stops_after_four_small_runs(self):
        spec = importlib.util.spec_from_file_location("a3_pipeline_sequence", ROOT / "nanochat_modal.py")
        pipeline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pipeline)
        with tempfile.TemporaryDirectory() as temporary:
            smoke_dir = Path(temporary) / "part5" / "final-d12-s42-smoke"
            smoke_dir.mkdir(parents=True)
            (smoke_dir / "smoke.log").write_text("| loss: 10.0 |\n| loss: 5.0 |\n")
            with patch.object(pipeline, "NANOCHAT_CACHE", temporary), \
                 patch.object(pipeline, "WANDB", True), \
                 patch.object(pipeline, "_setup_cache"), \
                 patch.object(pipeline.volume, "commit"), patch.object(pipeline.volume, "reload"), \
                 patch.object(pipeline.stage_part5_preflight, "remote", return_value={}), \
                 patch.object(pipeline.smoke_test, "with_options") as smoke, \
                 patch.object(pipeline.stage_pretrain, "with_options") as train, \
                 patch.object(pipeline.stage_post_pretrain_eval, "with_options") as evaluate, \
                 patch.object(pipeline, "_part5_run_summary", side_effect=lambda depth: {"depth": depth}), \
                 redirect_stdout(io.StringIO()):
                result = pipeline.run_part5_small.local()
                self.assertEqual(result["status"], "completed-through-step-4")
                self.assertEqual(smoke.return_value.remote.call_count, 1)
                self.assertEqual([call.kwargs["depth"] for call in train.return_value.remote.call_args_list],
                                 [8, 10, 12, 14])
                self.assertEqual([call.kwargs["depth"] for call in evaluate.return_value.remote.call_args_list],
                                 [8, 10, 12, 14])
                with self.assertRaisesRegex(ValueError, "at most"):
                    pipeline.run_part5_small.local(budget_usd=50)


if __name__ == "__main__":
    unittest.main()
