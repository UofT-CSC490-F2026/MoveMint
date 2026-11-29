"""Stance and arm shifts from the reference reps, as the form_stance_arm model sees them."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd

from form_analysis.data import SHIFT_TOLERANCE, reference_shifts, relative_movement, relative_movement_frame


def rep(width, wrist=(0.1, -0.6, 0.05), person="p"):
    row = {"participant_id": person, "stance_width_norm": width}
    for side in ("left", "right"):
        row.update({f"{side}_wrist_{axis}_norm": value for axis, value in zip(("forward", "up", "out"), wrist)})
    return row


class ReferenceShiftTests(unittest.TestCase):
    references = [rep(1.5), rep(1.6), rep(1.7)]

    def test_normal_variation_counts_as_no_shift(self):
        shifts = reference_shifts(rep(1.6 + SHIFT_TOLERANCE["stance_width_shift"] / 2), self.references)
        self.assertEqual(shifts, {"stance_width_shift": 0.0, "arm_position_shift": 0.0})

    def test_wider_and_narrower_both_count(self):
        wide = reference_shifts(rep(2.4), self.references)["stance_width_shift"]
        narrow = reference_shifts(rep(0.8), self.references)["stance_width_shift"]
        self.assertAlmostEqual(wide, 0.8 - SHIFT_TOLERANCE["stance_width_shift"])
        self.assertAlmostEqual(narrow, wide)

    def test_arm_shift_is_the_wrist_distance_beyond_tolerance(self):
        moved = rep(1.6, wrist=(0.1 + 0.6, -0.6 + 0.8, 0.05))  # 1.0 torso lengths away
        self.assertAlmostEqual(reference_shifts(moved, self.references)["arm_position_shift"],
                               1.0 - SHIFT_TOLERANCE["arm_position_shift"])

    def test_missing_measurements_stay_unknown(self):
        hidden = rep(None, wrist=(None, None, None))
        self.assertEqual(reference_shifts(hidden, self.references),
                         {"stance_width_shift": None, "arm_position_shift": None})

    def test_one_hidden_arm_uses_the_other(self):
        row = rep(1.6, wrist=(0.1 + 0.6, -0.6 + 0.8, 0.05))
        row.update({f"left_wrist_{axis}_norm": None for axis in ("forward", "up", "out")})
        self.assertAlmostEqual(reference_shifts(row, self.references)["arm_position_shift"],
                               1.0 - SHIFT_TOLERANCE["arm_position_shift"])

    def test_training_and_inference_agree(self):
        rows = [rep(2.4, wrist=(0.5, -0.2, 0.3)), rep(0.9), rep(1.65)]
        frame = relative_movement_frame(pd.DataFrame(rows), pd.DataFrame(self.references))
        for index, row in enumerate(rows):
            single = relative_movement(row, self.references)
            for name in ("stance_width_shift", "arm_position_shift"):
                self.assertTrue(np.isclose(frame[name].iloc[index], single[name]), name)


if __name__ == "__main__":
    unittest.main()
