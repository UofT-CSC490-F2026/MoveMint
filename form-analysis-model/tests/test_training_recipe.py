"""train.py builds the app's default model with no options; feature sets are explicit; results are checked."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pyarrow as pa
import pyarrow.parquet as pq

import train as train_cli
from data_pipeline.shared.movement_features import FEATURES as MOVEMENT_FEATURES, VERSION
from form_analysis.contracts import FORM_FEATURES, FORM_INPUT_VERSION
from form_analysis.training import DEFAULT_RECIPE, check_recipe, train
from test_cohort_fitting import write_gold
from test_kinecal_integration import with_cohort_rows


def report(**overrides):
    base = {"features": list(FORM_FEATURES), "model_input_version": FORM_INPUT_VERSION,
            "selected_model": "logistic", "fit_assumed_normal": True,
            "counts": {"fitted_reps_by_source": {"ui_prmd": 100, "kinecal": 80}}}
    return {**base, **overrides}


class RecipeTests(unittest.TestCase):
    def test_cli_defaults_are_the_app_model(self):
        with mock.patch.object(train_cli, "train", return_value={"selected_model": "logistic"}) as fake, \
                mock.patch.object(train_cli, "latest_gold_run", return_value=Path("gold")):
            self.assertEqual(train_cli.main(["--output", "out"]), 0)
        options = fake.call_args.kwargs
        self.assertEqual(options["train_sources"], DEFAULT_RECIPE["train_sources"])
        self.assertTrue(options["fit_assumed_normal"])
        self.assertEqual((options["model_name"], options["feature_set"]), ("logistic", "form"))

    def test_cli_options_still_reach_every_variant(self):
        with mock.patch.object(train_cli, "train", return_value={"selected_model": "boosted_trees"}) as fake, \
                mock.patch.object(train_cli, "latest_gold_run", return_value=Path("gold")):
            train_cli.main(["--output", "out", "--train-sources", "ui_prmd", "--no-fit-assumed-normal",
                            "--model", "auto", "--features", "movement"])
        options = fake.call_args.kwargs
        self.assertEqual(options["train_sources"], ("ui_prmd",))
        self.assertFalse(options["fit_assumed_normal"])
        self.assertEqual((options["model_name"], options["feature_set"]), (None, "movement"))

    def test_check_accepts_a_matching_result(self):
        check_recipe(report(), train_sources=("ui_prmd", "kinecal"), fit_assumed_normal=True,
                     model_name="logistic", feature_set="form")
        check_recipe(report(features=list(FORM_FEATURES + MOVEMENT_FEATURES), model_input_version=VERSION,
                            selected_model="boosted_trees"),
                     train_sources=("ui_prmd",), fit_assumed_normal=True, model_name=None, feature_set="movement")

    def test_check_refuses_drift(self):
        cases = [
            (report(features=list(FORM_FEATURES + MOVEMENT_FEATURES)), "not the form set"),
            (report(model_input_version=VERSION), "model_input_version"),
            (report(selected_model="boosted_trees"), "instead of logistic"),
            (report(counts={"fitted_reps_by_source": {"ui_prmd": 100}}), "no fitted reps from kinecal"),
        ]
        for result, message in cases:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                check_recipe(result, train_sources=("ui_prmd", "kinecal"), fit_assumed_normal=True,
                             model_name="logistic", feature_set="form")

    def test_feature_set_is_explicit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rows = with_cohort_rows()
            manifest = write_gold(root, rows)
            with self.assertRaisesRegex(ValueError, "needs movement_features.parquet"):
                train(root, root / "movement", train_sources=("example",), selection_source="example",
                      manifest=manifest, feature_set="movement")
            movement = rows[["recording_id", "rep_index"]].copy()
            for name in MOVEMENT_FEATURES:
                movement[name] = 1.0
            movement["movement_feature_version"] = VERSION
            movement["movement_events_json"] = "[]"
            pq.write_table(pa.Table.from_pandas(movement), root / "movement_features.parquet")
            # A sidecar in the gold run no longer switches the feature set by itself.
            result = train(root, root / "form", train_sources=("example",), selection_source="example",
                           manifest=manifest)
            self.assertEqual(result["features"], list(FORM_FEATURES))
            self.assertEqual(result["feature_set"], "form")
            self.assertFalse((root / "movement").exists())


if __name__ == "__main__":
    unittest.main()
