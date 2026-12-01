"""The exercise table agrees with the trainers' own lists, so adding an exercise in one place
and not the other fails here instead of in a cloud run."""

import unittest

from infra.worker import exercise_training, training_worker
from infra.worker.exercise_routes import EXERCISE_TRAINER, FORM_TRAINER, ROUTES, route, trained_by
from infra.worker.workflow_worker import RUN_PREFIXES


class ExerciseRouteTests(unittest.TestCase):
    def test_table_matches_each_trainer(self):
        self.assertEqual(FORM_TRAINER, training_worker.TRAINER)
        self.assertEqual(EXERCISE_TRAINER, exercise_training.TRAINER)
        self.assertEqual(set(trained_by(FORM_TRAINER)), set(training_worker.EXERCISES))
        self.assertEqual(set(trained_by(EXERCISE_TRAINER)), set(exercise_training.EXERCISES))
        self.assertEqual(set(ROUTES), {*training_worker.EXERCISES, *exercise_training.EXERCISES})

    def test_every_route_names_a_gold_workflow_and_only_form_models_chain(self):
        for name, entry in ROUTES.items():
            with self.subTest(exercise=name):
                self.assertIn(entry.gold_dataset, RUN_PREFIXES)
                # The chain builds gold-<name> and its role may start only that gold workflow.
                self.assertEqual(entry.chain, entry.gold_dataset == "gold")

    def test_unknown_exercise_is_refused(self):
        with self.assertRaisesRegex(ValueError, "Unknown exercise"):
            route("squat")


if __name__ == "__main__":
    unittest.main()
