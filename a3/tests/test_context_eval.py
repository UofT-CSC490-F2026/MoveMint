"""Check that context-length comparisons score identical targets for both models."""

from dataclasses import dataclass
import importlib.util
import json
import os
from pathlib import Path
import shutil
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
        runner.prepare_experiment(cls.work, ROOT / "experiments/part4/part4.patch", Path(cls.temporary.name))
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
            with self.assertRaisesRegex(ValueError, "Found only 2"):
                self.evaluator.select_documents(Tokenizer(), 8, 3, seed=42, max_scanned=2)

        duplicates = [["same long document"] * 20]
        with patch.object(self.evaluator, "parquets_iter_batched", side_effect=lambda split: iter(duplicates)):
            with self.assertRaisesRegex(ValueError, "Found only 1"):
                self.evaluator.select_documents(Tokenizer(), 8, 2, seed=42)

    def test_bootstrap_is_paired_seeded_and_handles_single_document(self):
        stats = self.evaluator.paired_stats([-2.0, -1.0, -3.0], seed=12)
        self.assertEqual(stats, self.evaluator.paired_stats([-2.0, -1.0, -3.0], seed=12))
        self.assertEqual(stats["mean"], -2.0)
        self.assertLess(stats["bootstrap_95pct_interval"][1], 0)
        self.assertIsNone(self.evaluator.paired_stats([1.0])["bootstrap_95pct_interval"])

    def test_preflight_rejects_incompatible_cached_tokenizer(self):
        import argparse
        from unittest.mock import Mock
        import nanochat.tokenizer

        spec = importlib.util.spec_from_file_location("preflight_part4", self.work / "scripts/part4.py")
        experiment = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(experiment)
        tokenizer = Mock()
        tokenizer.get_vocab_size.return_value = 32768
        args = argparse.Namespace(smoke_test=False, vocab_size=4096)
        with patch.object(nanochat.tokenizer, "get_tokenizer", return_value=tokenizer):
            with self.assertRaisesRegex(ValueError, "Cached tokenizer has 32768"):
                experiment.preflight(args, Path("unused"), Path("unused"))

    def test_distant_context_control_and_document_regressions(self):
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

            def _compute_window_sizes(self, config):
                return [(config.sequence_len, 0)]

            def __call__(self, inputs, targets, loss_reduction):
                # Checkpoint 2 improves one document and regresses on the other.
                doc = targets[0, -1].item() // 100
                loss = 2.0 if self.config.sequence_len == 4 else 1.0 + 2.0 * doc
                # Unrelated distant text harms both documents, with targets fixed.
                if inputs[0, 0].item() // 100 != doc:
                    loss += 4.0
                return torch.full_like(targets, loss, dtype=torch.float32).flatten()

        docs = [dict(tokens=list(range(offset, offset + 9)), text_sha256=str(offset), row=index)
                for index, offset in enumerate((0, 100))]
        original = docs[0]["tokens"]
        control = self.evaluator.swap_distant_prefix(original, docs[1]["tokens"], 4)
        self.assertEqual(control[:4], docs[1]["tokens"][:4])
        self.assertEqual(control[4:], original[4:])
        with tempfile.TemporaryDirectory() as temporary:
            args = argparse.Namespace(device_type="cpu", checkpoint_dirs=[Path("short"), Path("long")],
                                      steps=[1, 2], lengths=[4, 8], num_docs=2, seed=42,
                                      target_tokens=2, output=Path(temporary) / "eval.json")
            with patch.object(self.evaluator, "compute_init", return_value=(False, 0, 0, 1, torch.device("cpu"))), \
                 patch.object(self.evaluator, "compute_cleanup"), \
                 patch.object(self.evaluator, "build_model", side_effect=[
                     (Model(4), None, {"model_config": {"sequence_len": 4}}),
                     (Model(8), None, {"model_config": {"sequence_len": 8}})]), \
                 patch.object(self.evaluator, "select_documents", return_value=docs), \
                 patch.object(self.evaluator, "list_parquet_files", return_value=["validation.parquet"]):
                self.evaluator.evaluate(args)
            result = json.loads(args.output.read_text(encoding="utf-8"))
        for row in result["conditions"]:
            if row["context_length"] == 4:
                self.assertNotIn("distant_context_control", row)
            else:
                self.assertEqual(row["distant_context_control"]["mean"], 4.0)
                self.assertEqual(row["distant_context_control"]["fraction_documents_hurt_by_swap"], 1.0)
        for row in result["checkpoint_deltas"]:
            self.assertEqual(row["mean"], 0.0)
            self.assertEqual(row["fraction_documents_improved"], 0.5)
            self.assertEqual(row["largest_regressions"][0]["text_sha256"], "100")
            self.assertEqual(row["largest_regressions"][0]["nll_increase"], 1.0)


if __name__ == "__main__":
    unittest.main()
