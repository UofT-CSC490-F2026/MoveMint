"""Configuration, source isolation, reproducibility, and failure recording."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("a3_run", ROOT / "run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerTests(unittest.TestCase):
    def plan(self, *args):
        return runner.make_plan(runner.parser().parse_args(args))

    def test_plan_defaults_and_legacy_alias(self):
        for option in ("--experiment", "--patch"):
            plan = self.plan(option, "part4", "--", "--smoke-test")
            self.assertEqual(plan["module"], "scripts.part4")
            self.assertEqual(plan["args"], ["--smoke-test"])
        with self.assertRaises(ValueError):
            self.plan("--module", "../invalid")

    def test_presets_compose_with_context_workflow(self):
        plan = self.plan("--experiment", "part4", "--variant", "peri-ln-rnope-swa", "--", "--seed", "7")
        self.assertEqual(plan["args"], ["--peri-ln", "--rope-pattern=RRRN", "--no-qk-norm", "--seed", "7"])
        self.assertIn("part4_peri-ln-rnope-swa", plan["run_id"])
        with self.assertRaisesRegex(ValueError, "stability presets"):
            self.plan("--experiment", "part4", "--variant", "peri-ln-lr04")
        with self.assertRaisesRegex(ValueError, "evaluation loads flags"):
            self.plan("--module", "scripts.base_eval", "--variant", "peri-ln")

    def test_base_train_generates_unique_checkpoint_tag(self):
        plan = self.plan("--variant", "rnope")
        self.assertEqual(plan["args"][:2], ["--model-tag", plan["run_id"]])
        plan = self.plan("--", "--model-tag=custom")
        self.assertEqual(plan["args"], ["--model-tag=custom"])

    def test_dry_run_creates_no_outputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "absent"
            result = subprocess.run([sys.executable, str(ROOT / "run.py"), "--experiment", "part4", "--dry-run",
                                     "--output-dir", str(output)], text=True, capture_output=True, check=True)
            self.assertEqual(json.loads(result.stdout)["experiment"], "part4")
            self.assertFalse(output.exists())

    def test_modal_uses_cuda_and_preserves_explicit_device(self):
        plan = self.plan("--experiment", "part4", "--target", "modal")
        self.assertEqual(plan["args"], ["--device-type", "cuda"])
        plan = self.plan("--experiment", "part4", "--target", "modal", "--", "--device-type=cpu")
        self.assertEqual(plan["args"], ["--device-type=cpu"])
        plan = self.plan("--experiment", "part4", "--target", "modal", "--gpu", "none", "--", "--preflight-only")
        self.assertEqual(plan["args"], ["--device-type", "cpu", "--preflight-only"])

    def test_isolated_source_snapshot_and_failure_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            fixture = Path(temporary) / "fixture"
            scripts = fixture / "nanochat/scripts"
            scripts.mkdir(parents=True)
            probe = scripts / "probe.py"
            probe.write_text(
                "import os\nfrom pathlib import Path\n"
                "assert Path(os.environ['NANOCHAT_RUN_DIR']).is_dir()\n"
                "Path(__file__).write_text('changed only in temporary copy')\n"
                "print('isolated source')\n", encoding="utf-8")
            (scripts / "__pycache__").mkdir()
            (scripts / "__pycache__/ignored.pyc").write_bytes(b"cache")
            before = probe.read_bytes()
            options = ["--module", "scripts.probe", "--output-dir", str(Path(temporary) / "outputs"),
                       "--data-dir", str(Path(temporary) / "cache")]
            with patch.object(runner, "ROOT", fixture):
                plan = runner.make_plan(runner.parser().parse_args(options))
                output = Path(runner.execute(plan))
                manifest = json.loads((output / "run.json").read_text())
                self.assertEqual(manifest["status"], "completed")
                self.assertEqual(probe.read_bytes(), before)
                with zipfile.ZipFile(output / manifest["source_archive"]) as archive:
                    self.assertEqual(archive.read("scripts/probe.py"), before)
                    self.assertFalse(any("__pycache__" in name for name in archive.namelist()))
                    restored = Path(temporary) / "restored"
                    archive.extractall(restored)
                    self.assertEqual(runner.source_digest(restored), manifest["source_sha256"])
                plan["run_id"] += "_failed"
                plan["module"] = "scripts.does_not_exist"
                with self.assertRaises(subprocess.CalledProcessError):
                    runner.execute(plan)
                failed = json.loads((output.parent / plan["run_id"] / "run.json").read_text())
                self.assertEqual(failed["status"], "failed")
                self.assertNotEqual(failed["returncode"], 0)


if __name__ == "__main__":
    unittest.main()
