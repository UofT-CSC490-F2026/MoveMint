"""Gold feature, baseline, split and config checks on synthetic landmarks."""

from datetime import datetime, timezone
import math
from pathlib import Path
import random
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from data_pipeline.shared.config import GoldConfig, PROJECT_ROOT
from data_pipeline.shared.features import (
    angle, apply_baselines, build_baselines, compute_rep_features, rise_phase, time_to_peak_frac,
)
from data_pipeline.shared.gold_schema import (
    PARTICIPANT_SPLIT_SCHEMA, REP_BASELINE_SCHEMA, REP_FEATURES_SCHEMA, REP_PREDICTION_SCHEMA,
    SESSION_CALIBRATION_SCHEMA, SESSION_REP_FEATURES_SCHEMA, SYNTHETIC_REP_SCHEMA,
)
from data_pipeline.shared.splits import assign_splits


def standing_pose(knee_bend_deg=0.0, lean_deg=0.0):
    """12 MediaPipe joints, hip-centred, y down; knees bend forward in z."""
    lean = math.radians(lean_deg)
    shoulder = (0.0, -0.5 * math.cos(lean), -0.5 * math.sin(lean))
    bend = math.radians(knee_bend_deg)
    joints = {}
    for side, x in ((0, 0.1), (1, -0.1)):
        joints[23 + side] = (x, 0.0, 0.0)
        joints[25 + side] = (x, 0.45, 0.0)
        joints[27 + side] = (x, 0.45 + 0.45 * math.cos(bend), -0.45 * math.sin(bend))
        joints[11 + side] = (x + shoulder[0], shoulder[1], shoulder[2])
        joints[13 + side] = (x * 2, -0.25, 0.0)
        joints[15 + side] = (x * 2, 0.0, 0.0)
    return joints


def frames_for(poses, *, interval_ms=33, drop=(), detected=None):
    frames = []
    for i, joints in enumerate(poses):
        landmarks = [{"joint_id": joint, "x": x, "y": y, "z": z, "visibility": None, "presence": None}
                     for joint, (x, y, z) in sorted(joints.items()) if joint not in drop]
        frames.append({"frame_index": i, "timestamp_ms": i * interval_ms,
                       "pose_detected": True if detected is None else detected[i],
                       "world_landmarks": landmarks})
    return frames


def sit_to_stand(n=60):
    bends = 90 * np.sin(np.linspace(0, np.pi, n))
    return [standing_pose(bend) for bend in bends]


class GeometryTests(unittest.TestCase):
    def test_knee_angles(self):
        straight, bent = standing_pose(0), standing_pose(90)
        self.assertAlmostEqual(float(angle([straight[23]], [straight[25]], [straight[27]])[0]), 180, delta=0.5)
        self.assertAlmostEqual(float(angle([bent[23]], [bent[25]], [bent[27]])[0]), 90, delta=0.5)

    def test_trunk_lean(self):
        upright = compute_rep_features(frames_for([standing_pose()] * 30), 0, 990)[0]
        tilted = compute_rep_features(frames_for([standing_pose(lean_deg=30)] * 30), 0, 990)[0]
        self.assertAlmostEqual(upright["trunk_lean_max_deg"], 0, delta=0.5)
        self.assertAlmostEqual(tilted["trunk_lean_max_deg"], 30, delta=0.5)

    def test_full_rep(self):
        values, _ = compute_rep_features(frames_for(sit_to_stand()), 0, 60 * 33)
        self.assertTrue(values["is_usable"])
        self.assertAlmostEqual(values["knee_angle_min_deg"], 90, delta=1.5)
        self.assertAlmostEqual(values["knee_angle_max_deg"], 180, delta=1.5)
        self.assertEqual((values["signal_leg"], values["start_posture"]), ("both", "standing"))
        self.assertAlmostEqual(values["rise_frac"], 0.5, delta=0.05)
        self.assertAlmostEqual(values["knee_peak_velocity_norm"],
                               values["knee_peak_velocity_dps"] * 60 * 0.033 / values["knee_rom_deg"], places=4)
        self.assertAlmostEqual(values["pelvis_rise_m"], 0.45, delta=0.02)
        self.assertIsNotNone(values["jerk_norm"])
        self.assertEqual(time_to_peak_frac(np.array([3.0, 1.0, 2.0]), flexion=False), 0.0)

    def test_rise_phase_for_both_conventions(self):
        t = np.linspace(0, 2, 21)
        standing_start = 180 - 90 * np.sin(np.pi * t / 2)   # stand -> sit -> stand; rise is the second half
        seated_start = 90 + 90 * np.sin(np.pi * t / 2)      # sit -> stand -> sit; rise is the first half
        self.assertEqual(rise_phase(standing_start, t), ("standing", 1.0))
        self.assertEqual(rise_phase(seated_start, t), ("seated", 1.0))
        self.assertEqual(rise_phase(np.full(21, 170.0), t), (None, None))


class QualityTests(unittest.TestCase):
    def test_missing_joint(self):
        values, _ = compute_rep_features(frames_for(sit_to_stand(), drop={11}), 0, 60 * 33)
        self.assertFalse(values["is_usable"])
        self.assertEqual(values["exclusion_reason"], "missing_joint")
        for name in ("trunk_lean_max_deg", "hip_angle_min_deg", "hip_rom_deg"):
            self.assertIsNone(values[name])
        self.assertIsNotNone(values["knee_rom_deg"])  # unaffected features are still computed

    def test_hidden_leg_uses_visible_leg(self):
        values, _ = compute_rep_features(frames_for(sit_to_stand(), drop={25}), 0, 60 * 33)
        self.assertTrue(values["is_usable"])
        self.assertEqual(values["signal_leg"], "right")
        self.assertAlmostEqual(values["knee_angle_min_deg"], 90, delta=1.5)
        self.assertIsNone(values["knee_asymmetry_max_deg"])

    def test_too_short(self):
        values, _ = compute_rep_features(frames_for(sit_to_stand(10)), 0, 10 * 33)
        self.assertEqual(values["exclusion_reason"], "too_short")

    def test_low_detection_rate_and_short_gaps(self):
        detected = [i % 5 != 0 for i in range(60)]
        values, _ = compute_rep_features(frames_for(sit_to_stand(), detected=detected), 0, 60 * 33)
        self.assertEqual(values["exclusion_reason"], "low_detection_rate")
        self.assertAlmostEqual(values["detection_rate"], 0.8, places=6)
        self.assertAlmostEqual(values["knee_angle_min_deg"], 90, delta=2)

    def test_low_visibility_is_absent(self):
        frames = frames_for(sit_to_stand())
        for frame in frames:
            for landmark in frame["world_landmarks"]:
                landmark["visibility"] = 0.2 if landmark["joint_id"] in (26, 28) else 0.9
        values = compute_rep_features(frames, 0, 60 * 33)[0]
        self.assertEqual(values["signal_leg"], "left")  # side view: far leg below MIN_VISIBILITY
        self.assertTrue(values["is_usable"])

    def test_uneven_timestamps_are_resampled(self):
        frames = frames_for(sit_to_stand())
        for i, frame in enumerate(frames):
            frame["timestamp_ms"] = i * 33 + (15 if i % 2 else 0)
        values, resampled = compute_rep_features(frames, 0, 60 * 33)
        self.assertTrue(resampled)
        self.assertTrue(values["was_resampled"])
        self.assertTrue(values["is_usable"])


class BaselineAndSplitTests(unittest.TestCase):
    def rows(self):
        rows = []
        for p in range(4):
            for r in range(6):
                rows.append({"participant_id": f"d:p{p}", "exercise_id": "sit_to_stand",
                             "recording_id": f"d:p{p}_r{r}", "rep_index": 0,
                             "label_correct": r % 2 == 0, "is_usable": r != 1,
                             "knee_rom_deg": 90.0 + p + r, "hip_rom_deg": 80.0 + r,
                             "trunk_lean_max_deg": 20.0 + r, "knee_asymmetry_max_deg": 5.0 + r,
                             "rep_duration_ms": 2000 + 100 * r})
        return rows

    def test_baselines_ignore_labels(self):
        rows = self.rows()
        before = build_baselines(rows)
        labels = [row["label_correct"] for row in rows]
        random.Random(1).shuffle(labels)
        for row, label in zip(rows, labels):
            row["label_correct"] = label
        self.assertEqual(before, build_baselines(rows))
        # First 3 usable reps (r0, r2, r3; r1 is unusable) form the reference.
        self.assertEqual(before[0]["n_reps_used"], 3)
        self.assertEqual(before[0]["knee_rom_max_ref_deg"], 93.0)
        apply_baselines(rows, before)
        self.assertAlmostEqual(rows[2]["knee_rom_ratio_to_baseline"], 92 / 92)
        self.assertAlmostEqual(rows[5]["knee_rom_pct_of_person_max"], 95 / 93 * 100)
        self.assertAlmostEqual(rows[5]["trunk_lean_delta_deg"], 25 - 22)

    def participants(self):
        both = {True, False}
        return {**{f"a:s{i:02d}": ("a", both) for i in range(1, 11)},
                **{f"web:v{i}": ("web", {True}) for i in range(3)}}

    def test_split_is_deterministic_and_disjoint(self):
        when = datetime(2026, 1, 1, tzinfo=timezone.utc)
        first = assign_splits(self.participants(), seed=490, n_test=2, created_at=when)
        self.assertEqual(first, assign_splits(self.participants(), seed=490, n_test=2, created_at=when))
        ids = [row["participant_id"] for row in first]
        self.assertEqual(len(ids), len(set(ids)))
        a = [row for row in first if row["source_dataset"] == "a"]
        self.assertEqual(sum(row["split_role"] == "test" for row in a), 2)
        self.assertEqual(sum(row["split_role"] == "train_pool" for row in a), 8)
        self.assertTrue(all(row["split_role"] == "test" for row in first if row["source_dataset"] == "web"))
        folds = [row["cv_fold"] for row in first if row["split_role"] == "train_pool"]
        self.assertEqual(sorted(folds), list(range(8)))
        self.assertTrue(all(row["cv_fold"] is None for row in first if row["split_role"] == "test"))

    def test_split_keeps_previous_roles(self):
        first = assign_splits(self.participants())
        grown = {**self.participants(), "b:x1": ("b", {True, False}), "b:x2": ("b", {True, False}),
                 "b:x3": ("b", {True, False}), "a:s11": ("a", {True, False})}
        second = assign_splits(grown, previous=first)
        old = {row["participant_id"]: (row["split_role"], row["cv_fold"]) for row in first}
        new = {row["participant_id"]: (row["split_role"], row["cv_fold"]) for row in second}
        self.assertTrue(all(new[pid] == role for pid, role in old.items()))
        self.assertEqual(new["a:s11"], ("train_pool", 8))  # a already has test participants
        self.assertEqual(sum(new[pid][0] == "test" for pid in ("b:x1", "b:x2", "b:x3")), 2)


class SchemaAndConfigTests(unittest.TestCase):
    def dbml_columns(self, table):
        text = (PROJECT_ROOT / "data_pipeline/diagrams/gold_schema.dbml").read_text(encoding="utf-8")
        body = text.split(f"Table {table} {{", 1)[1].split("\n}", 1)[0]
        columns = []
        for line in body.splitlines():
            line = line.strip()
            if line.startswith(("indexes", "Note")):
                break  # columns come before the index and note blocks
            if not line or line.startswith("//"):
                continue
            if line.split()[0].isidentifier() and len(line.split()) > 1:
                columns.append(line.split()[0])
        return columns

    def test_schema_fields_match_dbml(self):
        for table, schema in (("GoldRepFeatures", REP_FEATURES_SCHEMA), ("GoldRepBaseline", REP_BASELINE_SCHEMA),
                              ("GoldParticipantSplit", PARTICIPANT_SPLIT_SCHEMA),
                              ("GoldSyntheticRepFeatures", SYNTHETIC_REP_SCHEMA),
                              ("GoldRepPrediction", REP_PREDICTION_SCHEMA),
                              ("GoldSessionRepFeatures", SESSION_REP_FEATURES_SCHEMA),
                              ("GoldSessionCalibration", SESSION_CALIBRATION_SCHEMA)):
            self.assertEqual(schema.names, self.dbml_columns(table), table)
            self.assertEqual(schema.metadata[b"gold_schema_version"], b"1")

    def test_gold_config_defaults_and_validation(self):
        config = GoldConfig.load(environ={})
        self.assertEqual(config.input_uri, str(PROJECT_ROOT / "data/sample-clean-data"))
        self.assertEqual(config.output_uri, str(PROJECT_ROOT / "data/gold"))
        self.assertEqual((config.split_seed, config.n_test_participants), (490, 2))
        self.assertEqual(GoldConfig.load(environ={"GOLD_SPLIT_SEED": "7"}).split_seed, 7)
        with self.assertRaises(ValueError):
            GoldConfig.load(environ={}, overrides={"GOLD_N_TEST_PARTICIPANTS": "0"})
        with self.assertRaises(ValueError):
            GoldConfig.load(environ={}, overrides={"GOLD_SPLIT_SEED": "-1"})


if __name__ == "__main__":
    unittest.main()
