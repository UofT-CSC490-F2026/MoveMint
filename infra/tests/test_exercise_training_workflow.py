"""Cloud training of the per-exercise models (exercise_model trainer), with S3 in memory."""

import json
import math
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from uuid import uuid4

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.exercise_gold import build_gold
from data_pipeline.tests.gold_fixtures import write_silver
from data_pipeline.tests.test_arm_features import arm_pose
from data_pipeline.tests.test_leg_features import leg_pose
from infra.scripts import workflow
from infra.tests.test_workflow import MemoryS3
from infra.worker import exercise_training, training_worker as training, workflow_worker as worker
from infra.worker.run_requests import success_reference

STORAGE = SimpleNamespace(raw_bucket="raw", cleaned_bucket="cleaned")
GOLD_RUN = "exercise-gold-ex"
OTHER_GOLD_RUN = "exercise-gold-ex-reseeded"  # same silver, another seeded split: other test people
SILVER_RUN = "ex-silver"


def write_exercise_silver(base, exercise, folder_name, pose, correct_peak, incorrect_peak, people=10, reps=12):
    """Raises whose correct reps reach correct_peak degrees and incorrect ones incorrect_peak, leaning."""
    folder = write_silver(base, folder_name, n_participants=people, reps=reps, prefix=folder_name)
    recordings = pq.read_table(folder / "recordings.parquet")
    recordings = recordings.set_column(recordings.schema.get_field_index("exercise_id"),
                                       recordings.schema.field("exercise_id"), pa.array([exercise] * recordings.num_rows))
    pq.write_table(recordings, folder / "recordings.parquet")
    correct = {a["recording_id"]: a["correct"] for a in pq.read_table(folder / "rep_annotations.parquet").to_pylist()}
    frames = pq.read_table(folder / "pose_frames.parquet").to_pylist()
    counts = {}
    for row in frames:
        counts[row["recording_id"]] = counts.get(row["recording_id"], 0) + 1
    rng = np.random.default_rng(490)
    shape = {rid: ((correct_peak if ok else incorrect_peak) + rng.normal(0, 3), 0.5 if ok else 6 + rng.normal(0, 1))
             for rid, ok in sorted(correct.items())}
    for row in frames:
        peak, lean = shape[row["recording_id"]]
        s = math.sin(math.pi * row["frame_index"] / (counts[row["recording_id"]] - 1))
        row["world_landmarks"] = pose(5 + (peak - 5) * s, lean=lean * s)
    pq.write_table(pa.Table.from_pylist(frames, schema=pq.read_schema(folder / "pose_frames.parquet")),
                   folder / "pose_frames.parquet")
    return folder


class ShoulderAbductionTrainingTests(unittest.TestCase):
    EXERCISE, SILVER_DATASET, FOLDER = "shoulder_abduction", "shoulder_abduction", "ui_prmd_shoulder_abduction"
    POSE, PEAKS = staticmethod(arm_pose), (150, 110)

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.silver = write_exercise_silver(root / "silver", cls.EXERCISE, cls.FOLDER, cls.POSE, *cls.PEAKS)
        cls.gold = build_gold(root / "silver", root / "gold", run_id=GOLD_RUN)
        cls.other_gold = build_gold(root / "silver", root / "other-gold", run_id=OTHER_GOLD_RUN, seed=7)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.s3 = MemoryS3()
        self.accept(SILVER_RUN, self.SILVER_DATASET, {name: self.silver / f"{name}.parquet"
                                           for name in ("recordings", "pose_frames", "rep_annotations")})
        reference, _ = success_reference(self.s3, "cleaned", SILVER_RUN)
        self.accept(GOLD_RUN, "exercise_gold", self.gold, inputs={"silver_runs": [reference]})
        self.accept(OTHER_GOLD_RUN, "exercise_gold", self.other_gold, inputs={"silver_runs": [reference]})

    def accept(self, run_id, dataset, files, inputs=None):
        """An accepted run holding these local files as its outputs, with verified.json and SUCCESS.json."""
        request = dict(run_id=run_id, dataset=dataset, manifest_uri=f"s3://raw/uploads/{run_id}/request.json",
                       manifest_version="1", manifest_sha256="0" * 64)
        attempt = str(uuid4())
        output = worker.attempt_location(request, attempt, "cleaned")
        outputs = {}
        for name, path in files.items():
            uri = worker.output_uri(output, dataset, name)
            self.s3.put_object(*worker.split_uri(uri), Body=Path(path).read_bytes())
            outputs[name] = worker.object_info(self.s3, uri)
        worker.put_json(self.s3, *worker.split_uri(output + "/verified.json"),
                        dict(request=request, attempt_id=attempt, outputs=outputs, verified=True,
                             summary={}, image="pinned", inputs=inputs or {}))
        return worker.record_success(self.s3, request, attempt, output)

    def train(self, run_id, recipe=None, baseline=None, gold_run=GOLD_RUN):
        recipe = recipe or exercise_training.default_recipe(self.EXERCISE)
        request = workflow.prepare_training(self.s3, STORAGE, run_id, gold_run, dict(recipe),
                                            baseline_run_id=baseline, exercise_id=self.EXERCISE)
        manifest = training.load_manifest(self.s3, request, "raw", "cleaned")
        attempt = str(uuid4())
        output = worker.attempt_location(request, attempt, "cleaned")
        training.process(self.s3, request, manifest, attempt, output)
        training.verify(self.s3, request, manifest, attempt, output)
        return worker.record_success(self.s3, request, attempt, output)

    def report(self, record):
        return json.loads(self.s3.objects[worker.split_uri(record["outputs"]["report"]["uri"])][0])

    def test_trains_verifies_publishes_and_promotes(self):
        record = self.train("train-sa-001")
        summary = record["summary"]
        self.assertEqual((summary["trainer"], summary["exercise_id"], summary["status"]),
                         ("exercise_model", self.EXERCISE, "registered"))
        self.assertEqual(summary["gold_run_id"], GOLD_RUN)
        self.assertEqual(set(record["outputs"]), training.EXERCISE_OUTPUTS)
        report = self.report(record)
        self.assertEqual(report["gold_run_id"], GOLD_RUN)
        self.assertEqual(report["input_sha256"]["movement_features.parquet"],
                         training.sha256(self.gold["movement_features"]))
        self.assertEqual(report["synthetic"]["source_roles"], ["test", "train_pool"])
        self.assertGreater(report["training_rows"]["synthetic"], 0)
        self.assertTrue(report["test_people"], "the fixture must have test people for the gate to compare")
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "shoulder-abduction-cloud-v1"
            provenance = workflow.promote(self.s3, STORAGE, "train-sa-001", destination)
            self.assertEqual(provenance["selected_model"], "logistic")
            import joblib
            model = joblib.load(destination / "model.joblib")
            example = json.loads((destination / "example-input.json").read_text(encoding="utf-8"))
            self.assertIsNotNone(model.predict(example["rep"], example["references"])["incorrect"])

    def test_a_second_model_is_gated_against_the_first(self):
        self.train("train-sa-001")
        summary = self.train("train-sa-002", baseline="train-sa-001")["summary"]
        self.assertEqual((summary["status"], summary["baseline_run"]), ("registered", "train-sa-001"))
        self.assertEqual({check["metric"] for check in summary["gate"]["checks"]},
                         {"false_alarm_rate", "incorrect_detection_rate"})

    def test_the_baseline_is_rescored_on_the_candidates_test_people(self):
        first = self.train("train-sa-001")
        second = self.train("train-sa-002", baseline="train-sa-001", gold_run=OTHER_GOLD_RUN)
        first_report, second_report = self.report(first), self.report(second)
        self.assertNotEqual(first_report["test_people"], second_report["test_people"],
                            "the two gold runs must hold out different people for this test to mean anything")
        import joblib
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.joblib"
            path.write_bytes(self.s3.objects[worker.split_uri(first["outputs"]["model"]["uri"])][0])
            model = joblib.load(path)
        expected = exercise_training.form_analysis("exercise_training").rescore_test(
            model, Path(self.other_gold["movement_features"]).parent, self.EXERCISE)
        self.assertEqual(expected["test_people"], second_report["test_people"])
        gate = second["summary"]["gate"]
        self.assertEqual(gate["baseline_scored_on"], "candidate_test_people")
        self.assertEqual({c["metric"]: c["baseline"] for c in gate["checks"]},
                         {k: v for k, v in expected["test_rates"].items() if v is not None})
        self.assertEqual({c["metric"]: c["candidate"] for c in gate["checks"]},
                         {k: second_report["test_rates"][k] for k in expected["test_rates"]
                          if expected["test_rates"][k] is not None})

    def test_real_reps_only_needs_no_silver(self):
        recipe = {**exercise_training.default_recipe(self.EXERCISE), "synthetic_weight": None}
        report = self.report(self.train("train-sa-real", recipe=recipe))
        self.assertIsNone(report["synthetic"])
        self.assertEqual(report["training_rows"]["synthetic"], 0)

    def test_wrong_gold_baseline_and_recipe_are_refused_before_upload(self):
        recipe = exercise_training.default_recipe(self.EXERCISE)
        with self.assertRaisesRegex(ValueError, "not a exercise_gold run"):
            workflow.prepare_training(self.s3, STORAGE, "train-bad", SILVER_RUN, dict(recipe),
                                      baseline_run_id=None, exercise_id=self.EXERCISE)
        for change, message in (({"synthetic_roles": ["everyone"]}, "synthetic_roles"),
                                ({"synthetic_weight": 1}, "synthetic_weight"), ({"extra": 1}, "exactly these fields")):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                workflow.prepare_training(self.s3, STORAGE, "train-bad", GOLD_RUN, {**recipe, **change},
                                          baseline_run_id=None, exercise_id=self.EXERCISE)
        self.assertFalse([key for _, key in self.s3.objects if key.startswith("uploads/train-bad/")])

    def test_cli_recipe_takes_only_exercise_options(self):
        args = SimpleNamespace(exercise=self.EXERCISE, seed=7, synthetic_weight=None, no_synthetic=True, train_sources=None,
                               selection_source=None, fit_assumed_normal=None, model=None, feature_set=None)
        self.assertEqual(workflow.training_recipe(args),
                         {**exercise_training.default_recipe(self.EXERCISE), "seed": 7, "synthetic_weight": None})
        with self.assertRaisesRegex(ValueError, "does not take --model"):
            workflow.training_recipe(SimpleNamespace(**{**vars(args), "model": "auto"}))


class SideLegRaiseTrainingTests(ShoulderAbductionTrainingTests):
    EXERCISE, SILVER_DATASET, FOLDER = "side_leg_raise", "rehab24", "rehab24"
    POSE, PEAKS = staticmethod(leg_pose), (40, 20)


if __name__ == "__main__":
    unittest.main()
