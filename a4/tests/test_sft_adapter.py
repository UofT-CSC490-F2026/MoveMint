"""Check expensive-run data selection without importing Modal or PyTorch locally."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


def adapter():
    module = ast.parse((ROOT / "a4/part2/modal_sft.py").read_text())
    function = next(node for node in module.body
                    if isinstance(node, ast.FunctionDef) and node.name == "adapted_sft")
    namespace = {}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "adapter", "exec"), namespace)
    return namespace["adapted_sft"]


def assigned_expression(text, name):
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name
                                               for target in node.targets):
            return ast.dump(node.value)
    raise AssertionError(f"No assignment to {name}")


class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = ROOT / "a3/nanochat"
        cls.original = (cls.source / "scripts/chat_sft.py").read_text()
        cls.adapt = staticmethod(adapter())

    def test_original_keeps_data_mixture_and_validation(self):
        text = self.adapt(self.source, "original")
        compile(text, "original_sft", "exec")
        for name in ("train_tasks", "train_dataset", "val_dataset"):
            self.assertEqual(assigned_expression(text, name), assigned_expression(self.original, name))
        self.assertNotIn("OpenMathTask", text)

    def test_combined_adds_openmath_without_replacing_original(self):
        text = self.adapt(self.source, "original-plus-openmath")
        compile(text, "combined_sft", "exec")
        for name in ("train_tasks", "val_dataset"):
            self.assertEqual(assigned_expression(text, name), assigned_expression(self.original, name))
        self.assertIn('train_tasks.append(OpenMathTask(os.environ["A4_DATA"], "train"))', text)

    def test_openmath_only_still_compiles(self):
        text = self.adapt(self.source, "openmath")
        compile(text, "openmath_sft", "exec")
        self.assertNotIn("train_tasks = [", text)

    def test_unknown_mixture_rejected(self):
        with self.assertRaises(ValueError):
            self.adapt(self.source, "typo")


if __name__ == "__main__":
    unittest.main()
