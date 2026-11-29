"""A separate side-leg-abduction recipe follows the reference-relative arm-model protocol."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import joblib
import numpy as np
import pandas as pd
from form_analysis.exercise_model import build_table, fit, leave_one_person_out

V4 = "exercise_measurements_v4"


def rows():
    rng = np.random.default_rng(490)
    rows = []
    for person in range(6):
        for i in range(12):
            rows.append({"participant_id": f"rehab24:{person}", "recording_id": f"video-{person}", "rep_index": i,
                         "exercise_id": "side_leg_raise", "is_usable": True, "label_correct": i < 7,
                         "label_source": "dataset", "leg_peak_abduction_deg": (42 if i < 7 else 22) + person + rng.normal(),
                         "leg_knee_min_deg": 175 + rng.normal(), "leg_forward_deg": 5 + rng.normal(),
                         "leg_hip_hike_norm": .01 + rng.normal(0, .001), "leg_trunk_side_lean_deg": 2 + rng.normal(0, .1)})
    return pd.DataFrame(rows)


class SideLegModelTests(unittest.TestCase):
    def test_separate_model_references_prediction_and_serialization(self):
        data = rows()
        table = build_table(data, "side_leg_raise")
        self.assertEqual(len(table), 6 * 9)
        model = fit(table, "side_leg_raise", input_version=V4)
        refs = data[(data.participant_id == "rehab24:0") & (data.rep_index < 3)].to_dict("records")
        self.assertFalse(model.predict(refs[0], refs)["incorrect"])
        low = {**refs[0], "leg_peak_abduction_deg": refs[0]["leg_peak_abduction_deg"] - 25}
        self.assertEqual(model.predict(low, refs)["cause"], "too_low")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.joblib"
            joblib.dump(model, path)
            loaded = joblib.load(path)
            self.assertEqual(loaded.exercise_id, "side_leg_raise")
            self.assertEqual(loaded.predict(low, refs), model.predict(low, refs))
        self.assertEqual(model.input_version, "exercise_measurements_v4")

    def test_subject_disjoint_cv_covers_each_real_rep_once(self):
        table = build_table(rows(), "side_leg_raise")
        total, folds = leave_one_person_out(table, "side_leg_raise", input_version=V4)
        self.assertEqual(len(folds), 6)
        self.assertEqual(total["real_correct"] + total["real_incorrect"], len(table))
