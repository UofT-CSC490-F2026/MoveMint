"""Check that context-length comparisons score identical targets for both models."""

from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import sys

ROOT = Path(__file__).resolve().parents[1]


class ContextEvalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.work = Path(cls.temporary.name) / "source"
        shutil.copytree(ROOT / "nanochat", cls.work)
        runner_spec = importlib.util.spec_from_file_location("context_test_runner", ROOT / "run.py")
        runner = importlib.util.module_from_spec(runner_spec)
        runner_spec.loader.exec_module(runner)
        snapshot = Path(cls.temporary.name) / "part4.patch"
        shutil.copyfile(ROOT / "experiments/part4.patch", snapshot)
        runner.apply_experiment_patch(cls.work, snapshot)
        sys.path.insert(0, str(cls.work))
        cls.environment = patch.dict(os.environ, {"NANOCHAT_BASE_DIR": str(Path(cls.temporary.name) / "cache")})
        cls.environment.start()
        spec = importlib.util.spec_from_file_location("part4_context_eval", cls.work / "scripts/context_eval.py")
        cls.evaluator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.evaluator)

    @classmethod
    def tearDownClass(cls):
        cls.environment.stop()
        sys.path.remove(str(cls.work))
        cls.temporary.cleanup()

    def test_matching_targets_and_context_windows(self):
        import argparse
        import torch

        @dataclass
        class Config:
            sequence_len: int
            n_embd: int = 32
            n_head: int = 1

        class Model:
            def __init__(self, length):
                self.config = Config(length)
                self.rotary_seq_len = 100
                self.observed = []

            def _compute_window_sizes(self, config):
                return [(config.sequence_len, 0)]

            def __call__(self, inputs, targets, loss_reduction):
                self.observed.append((inputs.shape[1], targets[0, -2:].tolist(), self.window_sizes))
                # Large non-target losses detect accidental averaging of the whole document.
                losses = torch.full_like(targets, 100, dtype=torch.float32)
                losses[:, -2:] = 1.0
                return losses.flatten()

        models = [Model(4), Model(8)]
        docs = [dict(tokens=list(range(9)), text_sha256="test", row=0)]
        with tempfile.TemporaryDirectory() as temporary:
            args = argparse.Namespace(device_type="cpu", checkpoint_dirs=[Path("short"), Path("long")],
                                      steps=[1, 2], lengths=[4, 8], num_docs=1, seed=42,
                                      target_tokens=2, output=Path(temporary) / "eval.json")
            with patch.object(self.evaluator, "compute_init", return_value=(False, 0, 0, 1, torch.device("cpu"))), \
                 patch.object(self.evaluator, "compute_cleanup"), \
                 patch.object(self.evaluator, "build_model", side_effect=[
                     (models[0], None, {"model_config": {"sequence_len": 4}}),
                     (models[1], None, {"model_config": {"sequence_len": 8}})]), \
                 patch.object(self.evaluator, "select_documents", return_value=docs), \
                 patch.object(self.evaluator, "list_parquet_files", return_value=["validation.parquet"]):
                self.evaluator.evaluate(args)
            result = json.loads(args.output.read_text(encoding="utf-8"))
        expected = [(4, [7, 8], [(4, 0)]), (8, [7, 8], [(8, 0)])]
        self.assertEqual(models[0].observed, expected)
        self.assertEqual(models[1].observed, expected)
        self.assertTrue(all(row["nll"] == 1.0 for row in result["conditions"]))
        self.assertEqual([row["extrapolated"] for row in result["conditions"]], [False, True, False, False])
        self.assertTrue(all(row["mean"] == 0 for row in result["checkpoint_deltas"]))

    def test_document_selection_is_seeded_and_rejects_short_corpus(self):
        class Tokenizer:
            def get_bos_token_id(self):
                return 0

            def encode(self, text, prepend):
                return [prepend, *range(len(text))]

        corpus = [["document" + str(i) for i in range(20)]]
        with patch.object(self.evaluator, "parquets_iter_batched", side_effect=lambda split: iter(corpus)):
            first = self.evaluator.select_documents(Tokenizer(), 8, 3, seed=42)
            again = self.evaluator.select_documents(Tokenizer(), 8, 3, seed=42)
            self.assertEqual(first, again)
            self.assertEqual(len({row["row"] for row in first}), 3)
            with self.assertRaisesRegex(ValueError, "Found only"):
                self.evaluator.select_documents(Tokenizer(), 100, 3, seed=42)


if __name__ == "__main__":
    unittest.main()
