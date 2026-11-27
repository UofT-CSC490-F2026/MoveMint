"""The committed default model loads and predicts with the repository's pinned scikit-learn."""

import json
import math
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.artifacts import load_model
from form_analysis.paths import DEFAULT_MODEL_PATH, PACKAGE_ROOT, ROOT


def pinned_sklearn(requirements: Path) -> str:
    match = re.search(r"^scikit-learn==(\S+)", requirements.read_text(encoding="utf-8"), re.MULTILINE)
    if match is None:
        raise AssertionError(f"{requirements} does not pin scikit-learn")
    return match.group(1)


class DefaultModelTests(unittest.TestCase):
    def test_default_model_predicts_its_example_input(self):
        example = json.loads((DEFAULT_MODEL_PATH.parent / "example-input.json").read_text(encoding="utf-8"))
        result = load_model(DEFAULT_MODEL_PATH).predict(example["rep"], example["calibration"])
        self.assertEqual(result["status"], "assessed")
        self.assertTrue(math.isfinite(result["probability_correct"]))

    def test_default_model_was_trained_with_the_pinned_scikit_learn(self):
        # A model pickled by another scikit-learn version can fail at predict time.
        report = json.loads((DEFAULT_MODEL_PATH.parent / "report.json").read_text(encoding="utf-8"))
        trained_with = report["versions"]["scikit-learn"]
        for requirements in (ROOT / "requirements.txt", PACKAGE_ROOT / "requirements.txt"):
            with self.subTest(requirements=requirements.relative_to(ROOT).as_posix()):
                self.assertEqual(trained_with, pinned_sklearn(requirements))


if __name__ == "__main__":
    unittest.main()
