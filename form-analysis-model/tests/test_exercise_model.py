"""Per-exercise model: reference-relative inputs, synthetic weighting, causes and saved predictions."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import joblib
import numpy as np
import pandas as pd

from form_analysis.exercise_model import (
    REFERENCE_REPS, build_table, fit, leave_one_person_out, relative_inputs, reference_medians, sample_weights,
)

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
        model = fit(build_table(data, "shoulder_abduction"), "shoulder_abduction")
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
        total, per_person = leave_one_person_out(table, "shoulder_abduction")
        self.assertEqual(total["real_correct"] + total["real_incorrect"], int((~table.synthetic).sum()))
        self.assertEqual(len(per_person), 5)


if __name__ == "__main__":
    unittest.main()
