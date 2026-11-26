"""Arm-position setting, reference check and gentle cue, separate from the classifier."""

from pathlib import Path
import sys
import tempfile
import unittest

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from form_analysis.arm_checks import (
    SUPPORT_CUE, arm_position_changed, check_arm_position, reference_arm_status, validate_arm_setting,
)
from form_analysis.demo_integration import DemoAnalysis
from form_analysis.session_data import load_session_features
from test_demo_integration import FakeModel, row


def armed(recording, index, position, exercise_id="sit_to_stand"):
    return {**row(recording, index), "exercise_id": exercise_id, "arm_position": position,
            "arm_support_type": "chair" if position == "hands_support" else None,
            "arm_position_version": "arm_position_v1"}


def references(*positions):
    return [{"arm_position": position} for position in positions]


class ArmCheckTests(unittest.TestCase):
    def test_reference_status(self):
        self.assertEqual(reference_arm_status(references("crossed", "free", "crossed"), "crossed"), "ok")
        self.assertEqual(reference_arm_status(references(*["hands_support"] * 3), "hands_support"), "ok")
        self.assertEqual(reference_arm_status(references("crossed", "hands_support", "crossed"), "crossed"), "mixed")
        self.assertEqual(reference_arm_status(references(*["hands_support"] * 3), "crossed"),
                         "different_from_setting")
        self.assertEqual(reference_arm_status(references("crossed", None, "crossed"), "crossed"), "unclear")
        with self.assertRaises(ValueError):
            validate_arm_setting("sideways")

    def test_cue_only_when_setting_excludes_support(self):
        support = {"arm_position": "hands_support", "arm_support_type": "thighs"}
        [finding] = check_arm_position(support, "crossed")
        self.assertEqual((finding["issue"], finding["support_type"], finding["cue"]),
                         ("hands_used_for_support", "thighs", SUPPORT_CUE))
        self.assertEqual(check_arm_position(support, "hands_support"), [])
        self.assertEqual(check_arm_position({"arm_position": "crossed"}, "crossed"), [])
        self.assertEqual(check_arm_position({}, "free"), [])

    def test_position_change_needs_known_positions(self):
        crossed = references("crossed", "free", "crossed")
        self.assertTrue(arm_position_changed({"arm_position": "hands_support"}, crossed))
        self.assertFalse(arm_position_changed({"arm_position": "free"}, crossed))
        self.assertFalse(arm_position_changed({}, crossed))
        self.assertFalse(arm_position_changed({"arm_position": "hands_support"}, references("crossed", None, "crossed")))


class ArmDemoTests(unittest.TestCase):
    def assess(self, positions, arm_setting, exercise_id="sit_to_stand"):
        model = FakeModel()
        rows = [armed("current", index, position, exercise_id) for index, position in enumerate(positions)]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "features.parquet"
            pq.write_table(pa.Table.from_pylist(rows), path)
            summary = {"recording_id": "current", "participant_id": "p",
                       "reps": [{"rep_index": index} for index in range(len(rows))]}
            DemoAnalysis(model=model).assess(summary, {"session_rep_features": str(path)},
                                             {"current": {"captured_at": "2026-11-22T14:00:00Z"}},
                                             llm=False, arm_setting=arm_setting)
        return summary, model

    def test_off_without_a_setting(self):
        summary, model = self.assess(["crossed"] * 3 + ["hands_support"], None)
        self.assertEqual(len(model.calls), 1)
        self.assertNotIn("arm_findings", summary["reps"][-1]["assessment"])
        self.assertIsNone(summary["form_analysis"]["reference_arm_status"])
        self.assertEqual(summary["reps"][-1]["arm_position"], "hands_support")

    def test_setting_is_ignored_for_other_exercises(self):
        summary, model = self.assess(["crossed"] * 3 + ["hands_support"], "crossed", exercise_id="squat")
        self.assertIsNone(summary["form_analysis"]["arm_setting"])
        self.assertNotIn("arm_findings", summary["reps"][-1]["assessment"])
        self.assertEqual(len(model.calls), 1)

    def test_support_after_crossed_references_cues_and_skips_form(self):
        summary, model = self.assess(["crossed"] * 3 + ["hands_support", "crossed"], "crossed")
        pushed, normal = (rep["assessment"] for rep in summary["reps"][3:])
        self.assertEqual(pushed["status"], "arm_position_changed")
        self.assertTrue(pushed["needs_review"])
        self.assertEqual(pushed["arm_findings"][0]["cue"], SUPPORT_CUE)
        self.assertEqual((normal["status"], normal["arm_findings"]), ("assessed", []))
        self.assertEqual(len(model.calls), 1)

    def test_people_who_need_their_hands_are_scored_without_cues(self):
        summary, model = self.assess(["hands_support"] * 4, "hands_support")
        self.assertEqual(summary["form_analysis"]["reference_arm_status"], "ok")
        self.assertEqual(summary["reps"][-1]["assessment"]["arm_findings"], [])
        self.assertEqual(len(model.calls), 1)

    def test_mismatched_references_ask_for_a_reset(self):
        for positions, status in ((["crossed", "hands_support", "crossed", "crossed"], "mixed"),
                                  (["hands_support"] * 4, "different_from_setting")):
            summary, model = self.assess(positions, "crossed")
            assessment = summary["reps"][-1]["assessment"]
            self.assertEqual((assessment["status"], assessment["reference_arm_status"]),
                             ("reference_arm_mismatch", status))
            self.assertEqual(model.calls, [])

    def test_session_data_joins_arm_positions(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            pq.write_table(pa.Table.from_pylist([row("current", 0)]), base / "features.parquet")
            pq.write_table(pa.Table.from_pylist([{"recording_id": "current", "rep_index": 0,
                                                  "arm_position": "crossed"}]), base / "arms.parquet")
            [joined] = load_session_features({"session_rep_features": base / "features.parquet",
                                              "arm_positions": base / "arms.parquet"})
            self.assertEqual(joined["arm_position"], "crossed")


if __name__ == "__main__":
    unittest.main()
