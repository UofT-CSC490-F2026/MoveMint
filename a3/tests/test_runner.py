"""Isolation, patch compatibility, failure recording, and CLI regression checks."""

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("a3_run", ROOT / "run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerTests(unittest.TestCase):
    def test_plan_defaults_and_validation(self):
        plan = runner.make_plan(runner.parser().parse_args(["--patch", "part4", "--", "--smoke-test"]))
        self.assertEqual(plan["module"], "scripts.part4")
        self.assertEqual(plan["args"], ["--smoke-test"])
        for bad in ("../part4", "missing", "part4;echo"):
            with self.assertRaises(ValueError):
                runner.make_plan(runner.parser().parse_args(["--patch", bad]))

    def test_dry_run_creates_no_outputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "absent"
            result = subprocess.run([sys.executable, str(ROOT / "run.py"), "--patch", "part4", "--dry-run",
                                     "--output-dir", str(output)], text=True, capture_output=True, check=True)
            self.assertEqual(json.loads(result.stdout)["patch"], "part4")
            self.assertFalse(output.exists())

    def test_modal_uses_cuda_and_preserves_explicit_device(self):
        plan = runner.make_plan(runner.parser().parse_args(["--patch", "part4", "--target", "modal"]))
        self.assertEqual(plan["args"], ["--device-type", "cuda"])
        plan = runner.make_plan(runner.parser().parse_args(
            ["--patch", "part4", "--target", "modal", "--", "--device-type=cpu"]))
        self.assertEqual(plan["args"], ["--device-type=cpu"])

    def test_patch_applies_and_keeps_source_unchanged(self):
        before = runner.source_digest(ROOT / "nanochat")
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary) / "nanochat"
            shutil.copytree(ROOT / "nanochat", work)
            subprocess.run(["git", "apply", "--check", str(ROOT / "experiments/part4.patch")], cwd=work, check=True)
            subprocess.run(["git", "apply", str(ROOT / "experiments/part4.patch")], cwd=work, check=True)
            import ast
            for name in ("base_train", "part4", "context_eval"):
                ast.parse((work / "scripts" / f"{name}.py").read_text(encoding="utf-8"))
            self.assertIn("schedule_iterations", (work / "scripts/base_train.py").read_text(encoding="utf-8"))
        self.assertEqual(before, runner.source_digest(ROOT / "nanochat"))

    def test_baseline_and_failure_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = Path(temporary) / "fixture"
            (fixture / "nanochat/scripts").mkdir(parents=True)
            (fixture / "nanochat/scripts/probe.py").write_text(
                "import os\nfrom pathlib import Path\n"
                "assert Path(os.environ['NANOCHAT_RUN_DIR']).is_dir()\n"
                "print('isolated baseline')\n", encoding="utf-8")
            options = ["--module", "scripts.probe", "--output-dir", str(Path(temporary) / "outputs"),
                       "--data-dir", str(Path(temporary) / "cache")]
            with patch.object(runner, "ROOT", fixture):
                plan = runner.make_plan(runner.parser().parse_args(options))
                output = Path(runner.execute(plan))
                self.assertEqual(json.loads((output / "run.json").read_text())["status"], "completed")
                self.assertIn("isolated baseline", next(output.glob("*.log")).read_text())
                plan["run_id"] += "_failed"
                plan["module"] = "scripts.does_not_exist"
                with self.assertRaises(subprocess.CalledProcessError):
                    runner.execute(plan)
                failed = json.loads((output.parent / plan["run_id"] / "run.json").read_text())
                self.assertEqual(failed["status"], "failed")
                self.assertNotEqual(failed["returncode"], 0)


if __name__ == "__main__":
    unittest.main()
