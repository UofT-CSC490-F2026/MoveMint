"""train_exercise: pinned gold and synthetic provenance, version check, CV without test people."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.exercise_gold import SPLIT_VERSION
from data_pipeline.synthetic_arm import provenance_metadata
from tests.test_exercise_model import rows
import train_exercise


class TrainExerciseTests(unittest.TestCase):
    def gold(self, root, run_id="exercise-gold-t", version="exercise_measurements_v4"):
        data = rows(people=6)
        real = data[data.label_source != "synthetic"].drop(columns=["synthetic_fault"]).assign(
            gold_run_id=run_id, feature_set_version=version)
        gold = root / run_id
        gold.mkdir()
        pq.write_table(pa.Table.from_pandas(real, preserve_index=False), gold / "movement_features.parquet")
        splits = [{"exercise_id": "shoulder_abduction", "participant_id": f"d:p{p}", "split_version": SPLIT_VERSION,
                   "split_role": "test" if p >= 4 else "train_pool", "cv_fold": None if p >= 4 else p}
                  for p in range(6)]
        pq.write_table(pa.Table.from_pylist(splits), gold / "participant_splits.parquet")
        synthetic = data[data.label_source == "synthetic"]
        return gold, synthetic

    def write_synthetic(self, path, synthetic, gold):
        table = pa.Table.from_pandas(synthetic, preserve_index=False)
        pq.write_table(table.replace_schema_metadata({b"synthetic_version": b"synth_arm_v1", b"seed": b"490",
                                                      **provenance_metadata(gold, ("test", "train_pool"))}), path)

    def test_report_pins_inputs_and_cv_leaves_out_test_people(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gold, synthetic = self.gold(root)
            self.write_synthetic(root / "synthetic.parquet", synthetic, gold)
            train_exercise.main(["--gold", str(gold), "--synthetic", str(root / "synthetic.parquet"),
                                 "--output", str(root / "model")])
            report = json.loads((root / "model/report.json").read_text())
            self.assertEqual(report["gold_run_id"], "exercise-gold-t")
            self.assertEqual(report["input_version"], "exercise_measurements_v4")
            self.assertEqual(set(report["input_sha256"]), {"movement_features.parquet", "participant_splits.parquet"})
            self.assertEqual(report["synthetic"]["source_roles"], ["test", "train_pool"])
            self.assertEqual(report["synthetic"]["sha256"], train_exercise.sha256(root / "synthetic.parquet"))
            self.assertEqual(len(report["cv_people"]), 4)
            cv = (root / "model/cv.csv").read_text()
            self.assertNotIn("d:p4", cv)
            self.assertNotIn("d:p5", cv)

    def test_synthetic_from_other_or_unnamed_gold_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gold, synthetic = self.gold(root)
            other, _ = self.gold(root, run_id="exercise-gold-other")
            self.write_synthetic(root / "other.parquet", synthetic, other)
            with self.assertRaisesRegex(ValueError, "was made from gold exercise-gold-other"):
                train_exercise.main(["--gold", str(gold), "--synthetic", str(root / "other.parquet"),
                                     "--output", str(root / "a")])
            pq.write_table(pa.Table.from_pandas(synthetic, preserve_index=False), root / "bare.parquet")
            with self.assertRaisesRegex(ValueError, "does not name the gold run"):
                train_exercise.main(["--gold", str(gold), "--synthetic", str(root / "bare.parquet"),
                                     "--output", str(root / "b")])

    def test_gold_with_a_feature_set_the_recipe_does_not_know_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            gold, _ = self.gold(Path(tmp), version="exercise_measurements_v1")
            with self.assertRaisesRegex(ValueError, "this gold is exercise_measurements_v1"):
                train_exercise.main(["--gold", str(gold), "--output", str(Path(tmp) / "m")])


if __name__ == "__main__":
    unittest.main()
