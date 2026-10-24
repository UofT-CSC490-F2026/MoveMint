"""Checks for the experiment-driven pipeline: reference reps, weights, train-vs-score sources,
selection, the model registry and the JSON export."""

from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from a2.models import eval as evaluation
from a2.models import train
from a2.models.experiment import CONFIGS_DIR, Experiment, load_experiment
from a2.models.export import export_model, predict_export, score_export
from a2.models.reference import RELATIVE_COLUMNS, apply_reference
from a2.models.registry import find_by_predictions, load_model, register, save_model
from a2.pipelines.gold import run_gold
from a2.pipelines.shared.config import GoldConfig
from a2.pipelines.tests.gold_fixtures import write_silver


def _rep(pid, recording, label, view="front", rom=60.0, lean=20.0, duration=3000):
    return {"participant_id": pid, "exercise_id": "sit_to_stand", "recording_id": recording, "rep_index": 0,
            "camera_view": view, "y": label, "knee_rom_deg": rom, "rep_duration_ms": duration,
            "trunk_lean_max_deg": lean, "knee_asymmetry_max_deg": 5.0, "source_dataset": "s"}


class ReferenceTests(unittest.TestCase):
    def test_reference_uses_other_correct_reps_same_view_first(self):
        data = pd.DataFrame([
            _rep("a", "r1", 0, lean=60.0),            # incorrect: never in a reference
            _rep("a", "r2", 1, lean=20.0),
            _rep("a", "r3", 1, lean=30.0),
            _rep("a", "r4", 1, view="side", lean=40.0),
            _rep("b", "r5", 1, lean=25.0),            # only correct rep of b: no reference
        ])
        out = apply_reference(data).set_index("recording_id")
        self.assertEqual(out.loc["r1", "trunk_lean_delta_deg"], 60.0 - 25.0)  # median of r2, r3 (front)
        self.assertEqual(out.loc["r2", "trunk_lean_delta_deg"], 20.0 - 30.0)  # r3 only: itself left out
        self.assertEqual(out.loc["r2", "reference_scope"], "same_view")
        self.assertEqual(out.loc["r4", "reference_scope"], "any_view")       # no other side rep
        self.assertEqual(out.loc["r4", "trunk_lean_delta_deg"], 40.0 - 25.0)
        self.assertEqual(out.loc["r5", "reference_scope"], "none")
        self.assertTrue(out.loc["r5", list(RELATIVE_COLUMNS)].isna().all())

    def test_gold_method_keeps_columns(self):
        data = pd.DataFrame([_rep("a", "r1", 1)]).assign(**dict.fromkeys(RELATIVE_COLUMNS, 7.0))
        self.assertTrue((apply_reference(data, "gold")[list(RELATIVE_COLUMNS)] == 7.0).all().all())


class WeightTests(unittest.TestCase):
    def test_people_classes_and_sources(self):
        frame = pd.DataFrame({
            "participant_id": ["a"] * 8 + ["b"] * 2 + ["v"] * 3,
            "source_dataset": ["lab"] * 10 + ["web"] * 3,
            "y": [1, 0] * 4 + [1, 0] + [1, 0, 0],
        })
        w = train.sample_weights(frame, person_weighting=True, source_shares={"web": 0.25})
        self.assertAlmostEqual(w.mean(), 1.0)
        share = lambda mask: w[mask].sum() / w.sum()
        self.assertAlmostEqual(share(frame["source_dataset"] == "web"), 0.25)
        lab = frame["source_dataset"] == "lab"
        self.assertAlmostEqual(w[lab & (frame["participant_id"] == "a")].sum(),
                               w[lab & (frame["participant_id"] == "b")].sum())  # person weighting
        for source in ("lab", "web"):
            mask = frame["source_dataset"] == source
            self.assertAlmostEqual(w[mask & (frame["y"] == 1)].sum(), w[mask & (frame["y"] == 0)].sum())
        self.assertIsNone(train.sample_weights(frame, person_weighting=False, source_shares=None))


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.tmp.name)
        write_silver(root / "silver", "clinic", n_participants=6, reps=6)
        write_silver(root / "silver", "senior", n_participants=4, reps=4)
        write_silver(root / "silver", "web", n_participants=2, reps=2, single_class=True)
        cls.gold_base = root / "gold"
        paths = run_gold(GoldConfig(str(root / "silver"), str(cls.gold_base), 490, 2),
                         now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        cls.data = train.load_gold(Path(paths["rep_features"]).parent)
        cls.calls = []

        def recording_fit(name, frame, columns, rule_features, seed, weights=None):
            cls.calls.append((name, frozenset(frame["participant_id"])))
            return train.fit_model(name, frame, columns, rule_features, seed, weights=weights)

        cls.experiment = Experiment(train_datasets=("clinic",), source_shares=None,
                                    selection={**Experiment().selection, "metric_source": "clinic"})
        cls.fitted = {}
        cls.rows, cls.report = train.run_training(cls.data, experiment=cls.experiment, timestamp="20260101T000000Z",
                                                  fit=recording_fit, fitted_out=cls.fitted)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_untrained_source_scored_in_cv_but_never_fitted(self):
        senior_pool = set(self.data.loc[(self.data["source_dataset"] == "senior")
                                        & (self.data["split_role"] == "train_pool"), "participant_id"])
        self.assertTrue(senior_pool)
        for _, participants in self.calls:
            self.assertFalse(participants & senior_pool)
        scored = {r["participant_id"] for r in self.rows if r["eval_role"] == "cv_validation"}
        self.assertTrue(senior_pool <= scored)
        combo = self.report["combos"][0]
        self.assertIn("senior", combo["cv_by_source"])
        self.assertFalse(self.report["train_pool"]["senior"]["trained_on"])

    def test_selection_follows_config(self):
        selected = next(c for c in self.report["combos"] if c["run_id"] == self.report["selected"]["run_id"])
        self.assertEqual(selected["feature_set"], "relative_only")
        best = max(c["cv_by_source"]["clinic"]["balanced_accuracy"]["mean"] for c in self.report["combos"]
                   if c["feature_set"] == "relative_only")
        self.assertEqual(selected["cv_by_source"]["clinic"]["balanced_accuracy"]["mean"], best)
        self.assertFalse(self.report["selection"]["false_alarm_rule"]["active"])  # too few correct web reps

    def test_false_alarm_rule_filters_candidates(self):
        combos = [{"run_id": n, "model_name": "logreg", "feature_set": "relative_only",
                   "cv": {}, "cv_by_source": {"lab": {"balanced_accuracy": {"mean": ba, "std": 0.0}},
                                              "web": {"false_alarm_rate": fa}}}
                  for n, ba, fa in (("loud", 0.9, 0.5), ("quiet", 0.8, 0.1))]
        pool = pd.DataFrame({"y": [1] * 5, "source_dataset": ["web"] * 5})
        experiment = Experiment(selection={"metric_source": "lab", "eligible_feature_sets": ["relative_only"],
                                           "false_alarm_source": "web", "max_false_alarm": 0.2,
                                           "min_correct_reps": 5})
        chosen, why = train.select_combo(combos, experiment, pool)
        self.assertEqual(chosen["run_id"], "quiet")
        self.assertTrue(why["false_alarm_rule"]["active"])
        chosen, why = train.select_combo(combos, replace(experiment, selection={**experiment.selection,
                                                                               "min_correct_reps": 6}), pool)
        self.assertEqual(chosen["run_id"], "loud")

    def test_configs_load(self):
        for path in sorted(CONFIGS_DIR.glob("*.json")):
            load_experiment(path).validate(train.FEATURE_SETS, train.MODELS)
        baseline = load_experiment(CONFIGS_DIR / "baseline_v1.json")
        self.assertEqual((baseline.reference, baseline.source_onehot, baseline.weighted), ("gold", True, False))
        with self.assertRaises(ValueError):
            load_experiment(None, reference="nope").validate(train.FEATURE_SETS, train.MODELS)

    def test_registry_and_export_round_trip(self):
        out = self.root / "out"
        paths = train.write_outputs(self.rows, self.report, out / "predictions", out / "reports")
        model = self.fitted[self.report["selected"]["run_id"]]
        model_dir = save_model(model, self.report, paths, out / "registry")
        loaded, card, _ = load_model(model_dir)
        self.assertEqual(card["status"], "candidate")
        self.assertEqual(card["input_features"], list(model.columns))
        frame = apply_reference(self.data, "correct_loo")
        np.testing.assert_allclose(loaded.predict_proba_correct(frame), model.predict_proba_correct(frame))
        self.assertEqual(find_by_predictions(paths["predictions"], out / "registry"), model_dir)
        with self.assertRaises(FileExistsError):
            save_model(model, self.report, paths, out / "registry")
        card = register(model_dir, {"passed": False, "reasons": ["x"]}, {}, out / "registry")
        self.assertEqual(card["status"], "rejected")
        self.assertFalse((out / "registry" / "LATEST").exists())
        card = register(model_dir, {"passed": True, "reasons": []}, {}, out / "registry")
        self.assertEqual((out / "registry" / "LATEST").read_text().strip(), card["model_id"])
        self.assertEqual(load_model(registry_dir=out / "registry")[1]["status"], "registered")

    def test_export_matches_fitted_models(self):
        frame = apply_reference(self.data, "correct_loo")
        frame.loc[frame.index[0], "trunk_lean_delta_deg"] = np.nan  # a missing input is imputed / skipped
        for name in ("logreg", "rules_v1"):
            model = self.fitted[f"{name}-relative_only-20260101T000000Z"]
            export = json.loads(json.dumps(export_model(model, reference_method="correct_loo")))
            expected = model.predict_proba_correct(frame)
            got = [score_export(export, rep) for rep in frame.to_dict("records")]
            np.testing.assert_allclose(got, expected, atol=1e-9)
            self.assertEqual(predict_export(export, frame.iloc[0].to_dict())["correct"],
                             bool(expected[0] >= model.threshold))
        self.assertIsNone(export_model(self.fitted["lightgbm-relative_only-20260101T000000Z"],
                                       reference_method="correct_loo"))

    def test_eval_compares_shared_participants(self):
        out = self.root / "eval"
        paths = train.write_outputs(self.rows, self.report, out / "predictions", out / "reports")
        candidate = evaluation.evaluate_run(paths["predictions"], self.gold_base, reports_dir=out / "reports",
                                            n_bootstrap=50)
        self.assertIn("senior", next(iter(candidate["combos"]))["cv_by_source"])
        self.assertEqual(candidate["headline_source"], "clinic")  # from the training report's selection
        sweep = next(iter(candidate["combos"]))["threshold_sweep"][0]
        self.assertIn("senior", sweep["cv_other_sources"])
        self.assertIn("## CV by source", evaluation.render_markdown({"timestamp": "t", "candidate": candidate}))
        comparison = evaluation.compare(candidate, candidate)
        self.assertTrue(comparison["gate"]["passed"])
        self.assertEqual(comparison["selected"]["cv_balanced_accuracy_delta"], 0.0)


if __name__ == "__main__":
    unittest.main()
