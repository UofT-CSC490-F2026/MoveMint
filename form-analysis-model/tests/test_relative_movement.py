"""Person-relative movement features: same transform in training and live scoring."""

from dataclasses import replace
from pathlib import Path
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from form_analysis.data import (
    FEATURES, ROOT, calibrated_rep, prepare_references, relative_movement, relative_movement_frame,
)
from form_analysis.model import FormModel, fit_estimator
from test_form_analysis import synthetic_rows

sys.path.insert(0, str(ROOT))
from data_pipeline.shared.movement_features import FEATURES as EXTRA, VERSION

STANCE = "stance_width_norm"


def with_movement(rows, values):
    return [{**row, **{name: values[i] for name in EXTRA}, "movement_feature_version": VERSION}
            for i, row in enumerate(rows)]


class RelativeMovementTests(unittest.TestCase):
    def test_difference_from_reference_median(self):
        calibration = [{STANCE: 1.0}, {STANCE: 3.0}, {STANCE: None}]
        out = relative_movement({STANCE: 5.0, "rep_index": 7}, calibration)
        self.assertEqual((out[STANCE], out["rep_index"]), (3.0, 7))
        self.assertIsNone(relative_movement({STANCE: 5.0}, [{STANCE: None}])[STANCE])
        self.assertIsNone(relative_movement({STANCE: None}, calibration)[STANCE])

    def test_frame_matches_single_rep_transform(self):
        rows = pd.DataFrame({"participant_id": ["a", "a", "b"], STANCE: [2.0, 4.0, 1.0]})
        calibration = pd.DataFrame({"participant_id": ["a", "a", "b", "b"], STANCE: [1.0, 2.0, 0.5, np.nan]})
        out = relative_movement_frame(rows, calibration)
        self.assertEqual(out[STANCE].tolist(), [0.5, 2.5, 0.5])
        self.assertEqual(rows[STANCE].tolist(), [2.0, 4.0, 1.0])  # input left raw
        single = relative_movement({STANCE: 4.0}, calibration[calibration.participant_id == "a"].to_dict("records"))
        self.assertEqual(single[STANCE], out[STANCE].iloc[1])

    def test_relative_model_scores_differences_but_reports_raw_measurements(self):
        raw = synthetic_rows()
        for name in EXTRA:
            raw[name] = np.where(raw.label_correct, 0.0, 3.0)
        inputs = FEATURES + EXTRA
        scored, _ = prepare_references(raw)
        estimator = fit_estimator("logistic", scored, 490, features=inputs)
        relative = FormModel("logistic", estimator, input_features=inputs, model_input_version=VERSION,
                             movement_reference="person_relative")
        records = with_movement(synthetic_rows().to_dict("records")[:4], [10.0, 10.0, 10.0, 13.0])
        rep, calibration = records[-1], records[:3]
        prediction = relative.predict(rep, calibration)
        expected = relative_movement(calibrated_rep(rep, calibration), calibration)
        frame = pd.DataFrame([[expected[name] for name in inputs]], columns=inputs, dtype=float)
        self.assertAlmostEqual(prediction["probability_correct"], estimator.predict_proba(frame)[0, 1])
        self.assertEqual(prediction["movement_reference"], "person_relative")
        self.assertEqual(prediction["movement_measurements"][STANCE], 13.0)
        stance = next(item for item in prediction["evidence"] if item["feature"] == STANCE)
        self.assertEqual(stance["value"], 3.0)
        self.assertEqual(stance["comparison"]["observed_value"], 13.0)
        self.assertEqual(stance["comparison"]["reference_value"], 10.0)
        raw_model = replace(relative, movement_reference="raw")
        self.assertNotAlmostEqual(raw_model.predict(rep, calibration)["probability_correct"],
                                  prediction["probability_correct"])

    def test_old_artifacts_default_to_raw(self):
        model = FormModel("logistic", None)
        del model.__dict__["movement_reference"]  # as unpickled from before the field existed
        self.assertEqual(model.movement_reference, "raw")


if __name__ == "__main__":
    unittest.main()
