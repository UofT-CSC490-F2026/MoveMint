"""Per-exercise model: reference-relative inputs, synthetic weighting, causes and saved predictions."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib
import json
import numpy as np
import pandas as pd

from form_analysis.exercise_model import (
    REFERENCE_REPS, build_table, check_gold_version, fit, leave_one_person_out, partition_table, relative_inputs,
    reference_medians, sample_weights,
)

V4 = "exercise_measurements_v4"
GOOD = {"arm_peak_elevation_deg": 155.0, "arm_elbow_min_deg": 162.0, "arm_plane_deg": 15.0,
        "arm_shoulder_hike_norm": 0.2, "arm_trunk_side_lean_deg": 1.5}


def rows(seed=0, people=5):
    rng = np.random.default_rng(seed)
    out = []
    for p in range(people):
        base = {k: v + rng.normal(0, 3 if k.endswith("deg") else 0.02) for k, v in GOOD.items()}
        for i in range(10):
            correct = i < 6
            rep = {k: v + rng.normal(0, 2 if k.endswith("deg") else 0.01) for k, v in base.items()}
            if not correct:
                rep["arm_peak_elevation_deg"] -= 30 if i % 2 else 5
                rep["arm_trunk_side_lean_deg"] += 3 if i % 2 else 10
            out.append({"participant_id": f"d:p{p}", "recording_id": f"d:p{p}_r{i:02d}", "rep_index": 0,
                        "exercise_id": "shoulder_abduction", "is_usable": True, "label_correct": correct,
                        "label_source": "dataset", **rep})
        for fault, column, delta in (("elbow_bent", "arm_elbow_min_deg", -30), ("shrug", "arm_shoulder_hike_norm", 0.15)):
            rep = {**base, column: base[column] + delta}
            out.append({"participant_id": f"d:p{p}", "recording_id": f"d:p{p}_r09#synthetic:{fault}", "rep_index": 0,
                        "exercise_id": "shoulder_abduction", "is_usable": True, "label_correct": False,
                        "label_source": "synthetic", "synthetic_fault": fault, **rep})
    return pd.DataFrame(out)


class ExerciseModelTests(unittest.TestCase):
    def test_correct_only_source_keeps_its_correct_reps_and_drops_its_incorrect_and_synthetic(self):
        data = rows()
        data["source_dataset"] = np.where(data.participant_id == "d:p0", "rehab24", "ui_prmd")
        table = build_table(data, "shoulder_abduction")
        rehab = table[table.participant_id == "d:p0"]
        self.assertTrue(len(rehab) > 0)
        self.assertTrue(rehab.label_correct.all())
        other = table[table.participant_id == "d:p1"]
        self.assertFalse(other.label_correct.all())
        self.assertTrue(other.synthetic.any())

    def split_rows(self, data):
        from data_pipeline.exercise_gold import exercise_splits
        return pd.DataFrame(exercise_splits([{**r, "source_dataset": "d"} for r in data.to_dict("records")]))

    def test_exercise_scoped_partition_excludes_test_people_and_their_synthetic_rows_from_cv(self):
        data = rows()
        split = self.split_rows(data)
        other = split.copy()
        other["exercise_id"] = "side_leg_raise"
        other["split_role"] = "test"
        other["cv_fold"] = None
        train, test = partition_table(build_table(data, "shoulder_abduction"), pd.concat([split, other]), "shoulder_abduction")
        self.assertEqual(train.participant_id.nunique(), 3)
        self.assertEqual(test.participant_id.nunique(), 2)
        self.assertFalse(set(train.participant_id) & set(test.participant_id))
        self.assertTrue(test.synthetic.any())
        _, cv = leave_one_person_out(train, "shoulder_abduction", input_version=V4)
        self.assertEqual(set(cv.participant_id), set(train.participant_id))
        self.assertFalse(set(cv.participant_id) & set(test.participant_id))
        self.assertEqual(set(cv.cv_fold), set(train.cv_fold))
        for invalid in (split.iloc[:-1], pd.concat([split, split.iloc[:1]]), split.drop(columns="cv_fold")):
            with self.assertRaises(ValueError):
                partition_table(build_table(data, "shoulder_abduction"), invalid, "shoulder_abduction")

    def test_training_cli_reports_train_only_cv_and_separate_heldout_results(self):
        import train_exercise

        data = rows()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data.assign(gold_run_id="g", feature_set_version=V4).to_parquet(root / "movement_features.parquet", index=False)
            self.split_rows(data).to_parquet(root / "participant_splits.parquet", index=False)
            train_exercise.main(["--exercise", "shoulder_abduction", "--gold", str(root), "--output", str(root / "model")])
            report = json.loads((root / "model/report.json").read_text())
            cv = pd.read_csv(root / "model/cv.csv")
            self.assertEqual(report["cv_scope"], "train_pool_only")
            self.assertEqual(len(report["cv_people"]), 3)
            self.assertEqual(len(report["test_people"]), 2)
            self.assertEqual(set(cv.participant_id), set(report["cv_people"]))
            self.assertFalse(set(cv.participant_id) & set(report["test_people"]))
            self.assertEqual(report["test_rows"]["real"], 14)
            self.assertEqual(report["training_rows"]["real"], 21)

    def test_inputs_are_relative_to_reference_medians_and_point_towards_the_fault(self):
        refs = [dict(GOOD), dict(GOOD), {**GOOD, "arm_peak_elevation_deg": 165.0}]
        medians = reference_medians(refs, "shoulder_abduction")
        values = relative_inputs({**GOOD, "arm_peak_elevation_deg": 125.0, "arm_elbow_min_deg": 150.0},
                                 medians, "shoulder_abduction")
        self.assertAlmostEqual(values["height_drop_deg"], 30)
        self.assertAlmostEqual(values["elbow_bend_deg"], 12)
        self.assertAlmostEqual(values["side_lean_shift_deg"], 0)
        with self.assertRaises(ValueError):
            reference_medians(refs[:2], "shoulder_abduction")

    def test_raising_higher_than_the_references_counts_as_zero_height_drop(self):
        medians = reference_medians([dict(GOOD)] * 3, "shoulder_abduction")
        high = relative_inputs({**GOOD, "arm_peak_elevation_deg": 175.0}, medians, "shoulder_abduction")
        self.assertEqual(high["height_drop_deg"], 0)
        unclipped = relative_inputs({**GOOD, "arm_peak_elevation_deg": 175.0}, medians, "shoulder_abduction", floor_zero=())
        self.assertAlmostEqual(unclipped["height_drop_deg"], -20)

    def test_a_model_applies_the_clipping_it_was_trained_with(self):
        data = rows()
        model = fit(build_table(data, "shoulder_abduction"), "shoulder_abduction", input_version=V4)
        self.assertEqual(model.recipe["floor_zero_inputs"], ["height_drop_deg"])
        references = data[data.recording_id.str.endswith(("r00", "r01", "r02")) & (data.participant_id == "d:p0")]
        references = references.to_dict("records")
        high = {**references[0], "arm_peak_elevation_deg": references[0]["arm_peak_elevation_deg"] + 25}
        self.assertEqual(model.predict(high, references)["inputs"]["height_drop_deg"], 0)
        model.recipe.pop("floor_zero_inputs")  # an artifact saved before clipping existed
        self.assertLess(model.predict(high, references)["inputs"]["height_drop_deg"], -20)

    def test_references_are_left_out_and_synthetic_reps_never_become_references(self):
        table = build_table(rows(), "shoulder_abduction")
        self.assertEqual(len(table), 5 * (10 - REFERENCE_REPS + 2))
        self.assertFalse(table.recording_id.str.endswith(("r00", "r01", "r02")).any())

    def test_synthetic_reps_get_their_share_of_the_incorrect_weight(self):
        table = build_table(rows(), "shoulder_abduction")
        w = sample_weights(table, 0.2)
        synthetic, incorrect = w[table.synthetic.values].sum(), w[(~table.synthetic & ~table.label_correct).values].sum()
        self.assertAlmostEqual(synthetic / (synthetic + incorrect), 0.2)

    def test_fit_flags_faults_names_causes_and_survives_saving(self):
        data = rows()
        model = fit(build_table(data, "shoulder_abduction"), "shoulder_abduction", input_version=V4)
        refs = data[data.recording_id.str.endswith(("r00", "r01", "r02")) & (data.participant_id == "d:p0")]
        references = refs.to_dict("records")
        with tempfile.TemporaryDirectory() as tmp:
            joblib.dump(model, Path(tmp) / "model.joblib")
            model = joblib.load(Path(tmp) / "model.joblib")
        ok = model.predict(references[0], references)
        low = model.predict({**references[0], "arm_peak_elevation_deg": references[0]["arm_peak_elevation_deg"] - 35},
                            references)
        self.assertFalse(ok["incorrect"])
        self.assertEqual((low["incorrect"], low["cause"]), (True, "too_low"))
        missing = model.predict({**references[0], "arm_plane_deg": None}, references)
        self.assertIsNone(missing["incorrect"])

    def test_leave_one_person_out_scores_every_real_rep_once(self):
        table = build_table(rows(), "shoulder_abduction")
        total, per_person = leave_one_person_out(table, "shoulder_abduction", input_version=V4)
        self.assertEqual(total["real_correct"] + total["real_incorrect"], int((~table.synthetic).sum()))
        self.assertEqual(len(per_person), 5)

    def test_unlabelled_reps_are_left_out_not_counted_incorrect(self):
        data = rows()
        data["label_correct"] = data.label_correct.astype(object)
        unlabelled = data.recording_id.str.endswith("_r08")
        data.loc[unlabelled, "label_correct"] = None
        table = build_table(data, "shoulder_abduction")
        self.assertEqual(len(table), 5 * (10 - REFERENCE_REPS + 2) - 5)
        self.assertFalse(table.recording_id.str.endswith("_r08").any())

    def test_gold_version_must_match_the_recipe_and_is_recorded(self):
        model = fit(build_table(rows(), "shoulder_abduction"), "shoulder_abduction",
                    input_version="exercise_measurements_v3")
        self.assertEqual(model.input_version, "exercise_measurements_v3")
        with self.assertRaisesRegex(ValueError, "this gold is exercise_measurements_v9"):
            check_gold_version("shoulder_abduction", "exercise_measurements_v9")
        with self.assertRaises(ValueError):
            check_gold_version("side_leg_raise", "exercise_measurements_v3")


if __name__ == "__main__":
    unittest.main()
