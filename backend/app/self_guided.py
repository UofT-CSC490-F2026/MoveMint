"""Free accounts: the sign-up self-check, and the starter plan it chooses.

Someone signing up without a care team answers four yes/no questions. Any red flag (chest pain, fainting,
a doctor said not to exercise...) means no account: they are asked to check with their doctor first, and the
app never offers them a plan. Otherwise they get a short, cautious plan:

  - a fall in the last year, a walker or cane, or not standing up from a chair without using their hands:
    everything with support (side leg raises holding a support, arm raises seated: tap-to-count, as the
    camera doesn't follow seated arm raises), the lowest targets, and no sit to stand: its instructions are
    for standing up unaided, which is the movement they told us isn't safe for them, and no one is watching
    how they move. A clinician can add it (with their own guidance) once they join one;
  - otherwise standing arm raises, side leg raises still holding a support (no clinician has seen their
    balance), sit to stand, and slightly higher targets.

Each exercise in it gets a "self_guided" baseline, so it is unlocked everywhere a baseline is checked
(saving results, Today, reminders, adherence). If they join a clinician later, these stay unlocked, and
anything the clinician adds needs a clinic introduction as usual.
"""

from pydantic import BaseModel

from . import patient_api
from .audit import record
from .clinician_api import PlanItemIn
from .models import Baseline, PlanChange, PlanItem

SUPPORTED_REPS = 5
STANDING_REPS = 8
MINUTES = 2


class SelfCheckIn(BaseModel):
    """The sign-up self-check, one yes/no question per screen."""

    model_config = {"extra": "forbid"}
    red_flags: bool  # chest pain, fainting or dizziness, or a doctor said not to exercise
    fallen_last_year: bool
    uses_walking_aid: bool  # a walker or a cane
    stands_without_hands: bool  # can stand up from a chair without using their hands


def needs_support(answers: SelfCheckIn):
    return answers.fallen_last_year or answers.uses_walking_aid or not answers.stands_without_hands


def starter_items(answers: SelfCheckIn):
    """The starter plan, as the clinician's plan editor would send it (checked the same way). Gentlest first."""
    supported = needs_support(answers)
    reps = SUPPORTED_REPS if supported else STANDING_REPS
    items = [
        {"exerciseId": "arm_abduction", "position": "seated" if supported else "standing"},
        {"exerciseId": "side_leg_raise", "position": "standing_with_support"},
        *([] if supported else [{"exerciseId": "sit_to_stand"}]),  # unaided only: see the module docstring
    ]
    return [PlanItemIn.model_validate({**item, "target": {"reps": reps}, "minutes": MINUTES}) for item in items]


def make_starter_plan(db, user, answers: SelfCheckIn, start):
    """Add the starter plan from `start` (their today), its self-guided baselines and its history entry.
    Not committed: it goes in with the account."""
    items = starter_items(answers)
    for position, item in enumerate(items):
        db.add(PlanItem(patient_id=user.id, exercise_id=item.exercise_id, position=position, start_date=start,
                        **item.prescription()))
        # Approved now on the app's clock, so adherence counts the plan from the day it started.
        db.add(Baseline(patient_id=user.id, exercise_id=item.exercise_id, method="self_guided",
                        approved_at=patient_api.utcnow(), note="Starter plan from the sign-up self-check"))
    db.add(PlanChange(patient_id=user.id, author_id=None, start_date=start,
                      items=[item.model_dump(by_alias=True, exclude_none=True) for item in items]))
    record(db, user, "plan.starter", user.id, supported=needs_support(answers), exercises=len(items))
    return items
