"""Which gold workflow and trainer handle each exercise, and whether the cloud chain can train it.

This is the one place the laptop scripts look this up (run_requests, chain, workflow, exercise_run).
Adding an exercise means adding a line here; test_exercise_routes checks this table against
the trainers' own lists (training_worker.EXERCISES and exercise_training.EXERCISES).
"""

from dataclasses import dataclass

FORM_TRAINER = "form_analysis"  # training_worker.TRAINER: the sit-to-stand form model
EXERCISE_TRAINER = "exercise_model"  # exercise_training.TRAINER: the per-exercise models


@dataclass(frozen=True)
class Route:
    gold_dataset: str  # the workflow that builds this exercise's gold run
    trainer: str
    chain: bool  # the silver → gold → training chain can run it end to end


ROUTES = {
    "sit_to_stand": Route("gold", FORM_TRAINER, chain=True),
    "shoulder_abduction": Route("exercise_gold", EXERCISE_TRAINER, chain=False),
    "side_leg_raise": Route("exercise_gold", EXERCISE_TRAINER, chain=False),
}


def route(exercise_id):
    try:
        return ROUTES[exercise_id]
    except KeyError:
        raise ValueError(f"Unknown exercise_id {exercise_id!r}; known: {', '.join(ROUTES)}") from None


def trained_by(trainer):
    """The exercises a trainer handles, in table order."""
    return tuple(name for name, entry in ROUTES.items() if entry.trainer == trainer)
