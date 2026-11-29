"""End-to-end gold pipeline checks on synthetic silver data."""

from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from data_pipeline.gold import main, run_gold
from data_pipeline.shared.config import GoldConfig
from data_pipeline.tests.gold_fixtures import write_silver


class GoldPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.silver = Path(self.tmp.name) / "silver"
        self.gold = Path(self.tmp.name) / "gold"
        write_silver(self.silver, "clinic", n_participants=5)
        write_silver(self.silver, "web", n_participants=2, reps=2, single_class=True)
        self.config = GoldConfig(str(self.silver), str(self.gold), 490, 2)

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, paths, name):
        return pq.read_table(paths[name]).to_pylist()

    def test_end_to_end(self):
        paths = run_gold(self.config, now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        features = self.read(paths, "rep_features")
        self.assertEqual(len(features), 5 * 4 + 2 * 2)
        self.assertTrue(all(row["is_usable"] for row in features))
        self.assertEqual({row["sensor"] for row in features}, {"synthetic"})
        self.assertEqual(features[0]["pose_model_version"], "synthetic_v1|silver_v3")
        self.assertEqual(len(self.read(paths, "rep_baselines")), 7)
        splits = {row["participant_id"]: row for row in self.read(paths, "participant_splits")}
        self.assertEqual(sum(row["split_role"] == "test" for pid, row in splits.items()
                             if pid.startswith("clinic")), 2)
        self.assertTrue(all(row["split_role"] == "test" for pid, row in splits.items() if pid.startswith("web")))
        run_id = Path(paths["rep_features"]).parent.name
        self.assertEqual((self.gold / "LATEST").read_text().strip(), run_id)
        metadata = pq.read_schema(paths["rep_features"]).metadata
        self.assertEqual(metadata[b"gold_run_id"].decode(), run_id)
        self.assertIn(b"feature_savgol", metadata)

    def test_new_dataset_keeps_existing_roles(self):
        first = run_gold(self.config, now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        write_silver(self.silver, "clinic2", n_participants=4)
        second = run_gold(self.config, now=datetime(2026, 1, 2, tzinfo=timezone.utc))
        old = {row["participant_id"]: (row["split_role"], row["cv_fold"]) for row in self.read(first, "participant_splits")}
        new = {row["participant_id"]: (row["split_role"], row["cv_fold"]) for row in self.read(second, "participant_splits")}
        self.assertTrue(all(new[pid] == role for pid, role in old.items()))
        self.assertEqual(len(new), len(old) + 4)

    def test_unsegmented_dataset_is_skipped(self):
        empty = write_silver(self.silver, "raw", n_participants=1)
        table = pq.read_table(empty / "rep_annotations.parquet")
        pq.write_table(table.slice(0, 0), empty / "rep_annotations.parquet")
        features = self.read(run_gold(self.config), "rep_features")
        self.assertFalse(any(row["source_dataset"] == "raw" for row in features))

    def test_new_exercise_reps_are_skipped_by_sit_to_stand_features(self):
        folder = write_silver(self.silver, "leg_raise", n_participants=1)
        path = folder / "recordings.parquet"
        table = pq.read_table(path)
        table = table.set_column(table.schema.get_field_index("exercise_id"), table.schema.field("exercise_id"),
                                 pa.array(["standing_straight_leg_raise"] * table.num_rows))
        pq.write_table(table, path)
        features = self.read(run_gold(self.config), "rep_features")
        self.assertEqual(len(features), 5 * 4 + 2 * 2)
        self.assertFalse(any(row["source_dataset"] == "leg_raise" for row in features))

    def test_existing_output_is_refused(self):
        argv = [str(self.silver), "--output", str(self.gold)]
        with patch("data_pipeline.gold.make_gold_run_id", return_value="gold-fixed"):
            self.assertEqual(main(argv), 0)
            with self.assertLogs("movemint.gold", level="ERROR") as logs:
                self.assertEqual(main(argv), 1)
        self.assertIn("Output already exists", logs.output[0])

    def test_unknown_exercise_fails(self):
        path = self.silver / "clinic" / "recordings.parquet"
        table = pq.read_table(path)
        rows = table.to_pylist()
        rows[0]["exercise_id"] = "squat"
        pq.write_table(table.from_pylist(rows, schema=table.schema), path)
        with self.assertRaisesRegex(ValueError, "unknown exercise_id"):
            run_gold(self.config)


if __name__ == "__main__":
    unittest.main()
