"""The models the pinned API release serves: the right files, unchanged, and scoring a fixed rep as expected.

The release (infra/envs/prod/api.auto.tfvars) names one model per exercise; publish_api_image.py builds the
image from those files. A model file replaced by mistake, a registry that drifts from the release, or a
library upgrade that changes scores would otherwise only show in prod: the API logs a model that fails to
load and keeps serving without it (session_analysis.py).
"""

import hashlib
import json
from pathlib import Path
import re
import sys
import unittest

import joblib

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.artifacts import load_model
from form_analysis.exercise_model import RECIPES, ExerciseFormModel
from form_analysis.exercise_registry import model_paths
from form_analysis.paths import ROOT

RELEASE = ROOT / "infra/envs/prod/api.auto.tfvars"

# SHA-256 of each released model.joblib and its score for the example-input.json rep next to it. Update
# these only with a new release, after evaluating the new model.
EXPECTED = {
    "sit_to_stand": dict(
        sha256="fb6145bbcbe19386334fd015e753ea1ac97dec7cd922a454c467013a4dfc3c41",
        probability_correct=0.8503352267393792),
    "shoulder_abduction": dict(
        sha256="d2bd411c6981c50bd115588507d3977cd1a0465130fad388ff253c34a3c68cca",
        probability=0.7870233246415528, incorrect=True, cause="trunk_lean"),
    "side_leg_raise": dict(
        sha256="818190b04da62bae2e9e173abcfbe5a912e77d73920b7cc56f61b125aeba9315",
        probability=0.15765503828483032, incorrect=False, cause=None),
}


def released_models():
    """{exercise: path} from the release comment publish_api_image.py writes."""
    match = re.search(r"\(models: ([^)]+)\)", RELEASE.read_text(encoding="utf-8"))
    if match is None:
        raise AssertionError(f"{RELEASE} names no models")
    return {exercise: ROOT / path for exercise, path in
            (item.strip().split("=", 1) for item in match.group(1).split(","))}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ReleasedModelTests(unittest.TestCase):
    def setUp(self):
        self.models = released_models()

    def test_release_and_registry_name_the_same_models(self):
        self.assertEqual(set(self.models), set(EXPECTED))
        for exercise, path in model_paths({}).items():
            with self.subTest(exercise=exercise):
                self.assertEqual(path.resolve(), self.models[exercise].resolve())

    def test_model_files_are_unchanged(self):
        for exercise, path in self.models.items():
            with self.subTest(exercise=exercise):
                self.assertEqual(sha256(path), EXPECTED[exercise]["sha256"])

    def test_cloud_trained_models_match_their_training_run(self):
        # cloud-run.json: the files the training run wrote (with SHA-256) and its acceptance gate.
        for exercise, path in self.models.items():
            record = path.parent / "cloud-run.json"
            if not record.is_file():
                continue
            with self.subTest(exercise=exercise):
                run = json.loads(record.read_text(encoding="utf-8"))
                self.assertTrue(run["gate"]["passed"])
                for name, digest in run["files"].items():
                    self.assertEqual(sha256(path.parent / name), digest, name)

    def test_sit_to_stand_scores_its_example_rep_as_released(self):
        path = self.models["sit_to_stand"]
        example = json.loads((path.parent / "example-input.json").read_text(encoding="utf-8"))
        result = load_model(path).predict(example["rep"], example["calibration"])
        self.assertEqual(result["status"], "assessed")
        self.assertAlmostEqual(result["probability_correct"], EXPECTED["sit_to_stand"]["probability_correct"],
                               places=9)

    def test_exercise_models_load_like_the_api_and_score_their_example_rep(self):
        for exercise, path in self.models.items():
            if exercise == "sit_to_stand":
                continue
            with self.subTest(exercise=exercise):
                model = joblib.load(path)
                # The checks session_analysis.py applies before serving a model.
                self.assertIsInstance(model, ExerciseFormModel)
                self.assertEqual(model.exercise_id, exercise)
                self.assertIn(model.input_version, RECIPES[exercise]["gold_versions"])
                example = json.loads((path.parent / "example-input.json").read_text(encoding="utf-8"))
                result = model.predict(example["rep"], example["references"])
                expected = EXPECTED[exercise]
                self.assertAlmostEqual(result["probability"], expected["probability"], places=9)
                self.assertEqual(result["incorrect"], expected["incorrect"])
                self.assertEqual(result["cause"], expected["cause"])


if __name__ == "__main__":
    unittest.main()
