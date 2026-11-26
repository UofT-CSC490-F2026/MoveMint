"""Opt-in fitting of assumed-normal cohort reps and a caller-fixed estimator."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pyarrow as pa
import pyarrow.parquet as pq

import train as train_cli
from form_analysis.data import prepare_references
from form_analysis.training import eligible_rows, fitting_rows, train
from test_kinecal_integration import with_cohort_rows


def write_gold(root: Path, rows) -> Path:
    splits = rows[["participant_id", "source_dataset", "split_role"]].drop_duplicates()
    splits["split_version"] = "split_v1"
    pq.write_table(pa.Table.from_pandas(rows.drop(columns="split_role")), root / "rep_features.parquet")
    pq.write_table(pa.Table.from_pandas(splits), root / "participant_splits.parquet")
    manifest = root / "manifest.json"
    manifest.write_text('{"sources": []}', encoding="utf-8")
    return manifest


class CohortFittingTests(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "manifest.json"
            manifest.write_text('{"sources": []}', encoding="utf-8")
            eligible, _ = eligible_rows(with_cohort_rows(), manifest)
        scored, _ = prepare_references(eligible)
        self.pool = scored[scored.split_role == "train_pool"]

    def test_assumed_normal_reps_are_fitted_only_when_opted_in(self):
        sources = ("example", "kinecal")
        default = fitting_rows(self.pool, sources)
        opted = fitting_rows(self.pool, sources, fit_assumed_normal=True)
        self.assertFalse(default.label_source.eq("assumed_normal").any())
        cohort = opted[opted.label_source.eq("assumed_normal")]
        self.assertEqual(set(cohort.participant_id), {"kinecal:train_pool"})
        self.assertTrue(cohort.label_correct.all())
        # Unlisted sources stay out even when opted in.
        self.assertFalse(fitting_rows(self.pool, ("example",), fit_assumed_normal=True)
                         .label_source.eq("assumed_normal").any())

    def test_training_records_opt_in_and_never_fits_test_people(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = write_gold(root, with_cohort_rows())
            report = train(root, root / "run", train_sources=("example", "kinecal"),
                           selection_source="example", manifest=manifest,
                           fit_assumed_normal=True, model_name="logistic")
        self.assertTrue(report["fit_assumed_normal"])
        self.assertIn("kinecal:train_pool", report["final_training_participants"])
        self.assertNotIn("kinecal:test", report["final_training_participants"])
        self.assertEqual(report["selected_model"], "logistic")
        self.assertEqual(set(report["cv"]), {"logistic"})
        self.assertEqual(report["selection_rule"], "fixed by caller: logistic")

    def test_unknown_model_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = write_gold(root, with_cohort_rows())
            with self.assertRaisesRegex(ValueError, "model must be one of"):
                train(root, root / "run", selection_source="example", manifest=manifest, model_name="svm")
            with self.assertRaises(SystemExit):
                train_cli.main(["--model", "svm"])


if __name__ == "__main__":
    unittest.main()
