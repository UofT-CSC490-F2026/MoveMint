"""UltraChat data preparation and the UltraChat SFT mixtures, without Modal, PyTorch or network.

python -m unittest discover -s a4/tests -t . -p test_ultrachat_data.py -v
"""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq

from a4.part2.ultrachat_data import UltraChatTask, clean_messages, prepare_dataset
from a4.tests import test_sft_adapter as adapter_tests

ROOT = Path(__file__).resolve().parents[2]


def convo(*texts):
    return [{"role": ("user", "assistant")[i % 2], "content": t} for i, t in enumerate(texts)]


SHORT = convo("hi", "hello there")
MULTI = convo("How are you?", "I am fine.", "And the fox?", "It jumps over the lazy dog.")
LONG = convo("tell me a long story", "the quick brown fox " * 400)
BAD_ORDER = [{"role": "assistant", "content": "hi"}, {"role": "user", "content": "hello"}]
EMPTY = convo("hi", "   ")
ENDS_USER = convo("hi", "hello", "bye")


class FakeTokenizer:
    """Same length rule as nanochat's renderer: BOS, then 2 special tokens around each turn."""
    def render_conversation(self, conversation, max_tokens=2048):
        messages = conversation["messages"]
        ids = [0] * (1 + sum(2 + len(m["content"].split()) for m in messages))
        mask = [0] + [1] * (len(ids) - 1)
        return ids[:max_tokens], mask[:max_tokens]


def length(messages):
    return len(FakeTokenizer().render_conversation({"messages": messages}, max_tokens=10**9)[0])


class CleanMessagesTests(unittest.TestCase):
    def test_valid_and_extra_keys_dropped(self):
        self.assertEqual(clean_messages(MULTI), MULTI)
        self.assertEqual(clean_messages([{"role": "user", "content": "a", "x": 1},
                                         {"role": "assistant", "content": "b"}]), convo("a", "b"))

    def test_rejections(self):
        for bad, reason in [([], "too_few_turns"), (BAD_ORDER, "bad_role_order"),
                            (EMPTY, "empty_content"), (ENDS_USER, "ends_with_user")]:
            with self.assertRaisesRegex(ValueError, reason):
                clean_messages(bad)


class PrepareTests(unittest.TestCase):
    """prepare_dataset against one local parquet shard standing in for the Hub."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        shard = tmp / "shard.parquet"
        rows = [SHORT, LONG, MULTI, BAD_ORDER, EMPTY, ENDS_USER]
        pq.write_table(pa.table({"prompt": ["p"] * len(rows), "messages": rows}), shard)
        info = {"sha": "abc123", "siblings": [{"rfilename": "data/train_sft-00000-of-00001.parquet"},
                                              {"rfilename": "data/test_sft-00000-of-00001.parquet"}]}

        def urlopen(request, timeout=None):
            if request.full_url.endswith("/api/datasets/HuggingFaceH4/ultrachat_200k"):
                return io.BytesIO(json.dumps(info).encode())
            assert request.full_url.endswith("/resolve/abc123/data/train_sft-00000-of-00001.parquet")
            return io.BytesIO(shard.read_bytes())

        patcher = mock.patch("urllib.request.urlopen", urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.output = tmp / "prepared"

    def test_long_rows_skipped_not_truncated(self):
        limit = length(LONG) - 1
        manifest = prepare_dataset(self.output, FakeTokenizer(), max_tokens=limit)
        self.assertEqual(manifest["revision"], "abc123")
        self.assertEqual(manifest["counts"], {"seen": 6, "train": 2, "over_context": 1,
                                              "invalid_bad_role_order": 1, "invalid_empty_content": 1,
                                              "invalid_ends_with_user": 1})
        task = UltraChatTask(self.output)
        kept = sorted(len(task[i]["messages"]) for i in range(len(task)))
        self.assertEqual(kept, [2, 4])  # SHORT and MULTI, whole; LONG skipped
        for i in range(len(task)):
            self.assertLessEqual(length(task[i]["messages"]), limit)

    def test_manifest_reused_and_settings_checked(self):
        limit = length(LONG) - 1
        first = prepare_dataset(self.output, FakeTokenizer(), max_tokens=limit)
        self.assertEqual(prepare_dataset(self.output, FakeTokenizer(), max_tokens=limit), first)
        with self.assertRaisesRegex(ValueError, "different settings"):
            prepare_dataset(self.output, FakeTokenizer(), max_tokens=limit + 1)


class UltraChatMixtureTests(unittest.TestCase):
    """Each UltraChat mixture is the original script plus exactly its added datasets."""
    @classmethod
    def setUpClass(cls):
        cls.source = ROOT / "a3/nanochat"
        cls.adapt = staticmethod(adapter_tests.adapter())
        cls.original = cls.adapt(cls.source, "original")

    def test_mixtures_only_append_datasets(self):
        openmath = 'from openmath_data import OpenMathTask\ntrain_tasks.append(OpenMathTask(os.environ["A4_DATA"], "train"))\n'
        ultra = 'from ultrachat_data import UltraChatTask\ntrain_tasks.append(UltraChatTask(os.environ["A4_ULTRACHAT_DATA"]))\n'
        line = "train_dataset = TaskMixture(train_tasks)"
        expected = {
            "original-plus-openmath": self.original.replace(line, openmath + line, 1),
            "original-plus-ultrachat": self.original.replace(line, ultra + line, 1),
            "original-plus-openmath-plus-ultrachat": self.original.replace(line, openmath + ultra + line, 1),
        }
        for mixture, text in expected.items():
            with self.subTest(mixture=mixture):
                self.assertEqual(self.adapt(self.source, mixture), text)
                compile(text, mixture, "exec")
                self.assertEqual(adapter_tests.assigned_expression(text, "val_dataset"),
                                 adapter_tests.assigned_expression(self.original, "val_dataset"))


if __name__ == "__main__":
    unittest.main()
