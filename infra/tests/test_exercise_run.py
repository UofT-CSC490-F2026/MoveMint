"""exercise_run: silver, then gold (with any extra silver runs), then optional training, all mocked."""

from contextlib import contextmanager, redirect_stdout
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from infra.scripts import exercise_run as runner, run_monitor as monitor
from infra.worker.exercise_training import default_recipe

BATCH, EXERCISE = "mobility-test", "shoulder_abduction"
SILVER = f"{BATCH}-{EXERCISE}"
GOLD, TRAIN = "exercise-gold-sa-test", "train-sa-test"
BASELINE_GOLD = "exercise-gold-sa-old"  # the gold run the --baseline model trained on


class ExerciseRunTests(unittest.TestCase):
    def run_main(self, argv, accepted=(), built_from=None, built_previous=None):
        """Run main with AWS mocked: every started execution is accepted at once."""
        accepted, started, calls = set(accepted), [], {}
        storage = SimpleNamespace(raw_bucket="raw", cleaned_bucket="clean", region="us-east-2")

        @contextmanager
        def environment(_):
            yield storage

        def dataset(s3, storage, run_id):
            if run_id not in accepted:
                return None
            return ("exercise_gold" if run_id.startswith("exercise-gold-") else
                    "training" if run_id.startswith("train-") else EXERCISE)

        def start(sfn, settings, request):
            started.append(request["run_id"])
            accepted.add(request["run_id"])
            return f"arn:{request['run_id']}"

        def record(s3, bucket, key):
            run_id = key.split("/")[1]
            summary = {"status": "registered", "gate": {"passed": True, "reasons": []}} if run_id.startswith("train-") else {}
            return {"request": {"run_id": run_id}, "summary": summary}, b""

        def prepare_gold(s3, storage, run_id, silver_runs, previous_run, dataset):
            calls["gold"] = {"run_id": run_id, "silver_runs": silver_runs, "previous": previous_run, "dataset": dataset}
            return {"run_id": run_id}

        def inputs(s3, storage, run_id):
            if run_id.startswith("train-"):
                return {"gold_run": {"run_id": BASELINE_GOLD}}
            return {"silver_runs": [{"run_id": r} for r in built_from or []],
                    "previous_gold": {"run_id": built_previous} if built_previous else None}

        def prepare_training(s3, storage, run_id, gold_run_id, recipe, *, baseline_run_id, exercise_id):
            calls["training"] = {"run_id": run_id, "gold": gold_run_id, "recipe": recipe,
                                 "baseline": baseline_run_id, "exercise": exercise_id}
            return {"run_id": run_id}

        sfn = Mock()
        sfn.get_paginator.return_value.paginate.return_value = [{"executions": []}]
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(output), \
             patch.object(runner, "environment_storage", side_effect=environment), \
             patch.object(monitor, "aws_client", side_effect=lambda name: sfn if name == "stepfunctions" else Mock()), \
             patch.object(monitor, "refresh_credentials"), \
             patch.object(runner, "accepted_dataset", side_effect=dataset), \
             patch.object(monitor, "accepted_dataset", side_effect=dataset), \
             patch.object(runner, "accepted_inputs", side_effect=inputs), \
             patch.object(runner, "prepare_from_s3", side_effect=lambda s3, st, ds, run_id, prefix: {"run_id": run_id}), \
             patch.object(runner, "prepare_gold", side_effect=prepare_gold), \
             patch.object(runner, "prepare_training", side_effect=prepare_training), \
             patch.object(runner, "workflow_settings", return_value={"state_machine_arn": "machine"}), \
             patch.object(monitor, "start", side_effect=start), \
             patch.object(monitor, "get_json", side_effect=record), \
             patch.object(runner.time, "sleep"):
            runner.main([*argv, "--report", str(Path(directory) / "report.json")])
        return started, calls, output.getvalue()

    def test_extra_silver_runs_go_into_gold_and_training_follows_it(self):
        started, calls, output = self.run_main(
            ["--batch", BATCH, "--exercise", EXERCISE, "--extra-silver-runs", "rehab24-r2", "--gold-run-id", GOLD,
             "--train", TRAIN, "--baseline", "train-sa-old"], accepted={"rehab24-r2", "train-sa-old"})
        self.assertEqual(started, [SILVER, GOLD, TRAIN])
        # The baseline's split carries forward, so its training people never become test people.
        self.assertEqual(calls["gold"], {"run_id": GOLD, "silver_runs": [SILVER, "rehab24-r2"],
                                         "previous": BASELINE_GOLD, "dataset": "exercise_gold"})
        self.assertEqual(calls["training"], {"run_id": TRAIN, "gold": GOLD, "recipe": default_recipe(EXERCISE),
                                             "baseline": "train-sa-old", "exercise": EXERCISE})
        self.assertIn(f"{TRAIN}: registered", output)

    def test_without_train_it_stops_after_gold(self):
        started, calls, _ = self.run_main(["--batch", BATCH, "--exercise", EXERCISE])
        self.assertEqual(started, [SILVER, f"exercise-gold-{BATCH}-{EXERCISE}"])
        self.assertIsNone(calls["gold"]["previous"])
        self.assertNotIn("training", calls)

    def test_no_synthetic_trains_on_real_reps_only(self):
        _, calls, _ = self.run_main(["--batch", BATCH, "--exercise", EXERCISE, "--train", TRAIN, "--no-synthetic"])
        self.assertIsNone(calls["training"]["recipe"]["synthetic_weight"])

    def test_accepted_gold_is_reused_only_with_the_same_silver_runs(self):
        argv = ["--batch", BATCH, "--exercise", EXERCISE, "--extra-silver-runs", "rehab24-r2", "--gold-run-id", GOLD]
        started, _, _ = self.run_main(argv, accepted={SILVER, "rehab24-r2", GOLD}, built_from=["rehab24-r2", SILVER])
        self.assertEqual(started, [])
        with self.assertRaisesRegex(ValueError, "was built from"):
            self.run_main(argv, accepted={SILVER, "rehab24-r2", GOLD}, built_from=[SILVER])
        trained = [*argv, "--train", TRAIN, "--baseline", "train-sa-old"]
        everything = {SILVER, "rehab24-r2", GOLD, "train-sa-old"}
        with self.assertRaisesRegex(ValueError, "does not carry forward"):
            self.run_main(trained, accepted=everything, built_from=[SILVER, "rehab24-r2"])
        started, _, _ = self.run_main(trained, accepted=everything, built_from=[SILVER, "rehab24-r2"],
                                      built_previous=BASELINE_GOLD)
        self.assertEqual(started, [TRAIN])

    def test_bad_option_combinations_are_refused_before_anything_starts(self):
        for argv in (["--extra-silver-runs", "rehab24-r2"],
                     ["--gold-run-id", "gold-x"],
                     ["--baseline", "train-sa-old"],
                     ["--train", "train-x", "--exercise", EXERCISE, "side_leg_raise"],
                     ["--train", "train-x", "--exercise", "tandem_stance"],
                     ["--train", "sa-x"]):
            if "--exercise" not in argv:
                argv = [*argv, "--exercise", EXERCISE]
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), \
                 patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                runner.main(["--batch", BATCH, *argv])


if __name__ == "__main__":
    unittest.main()
