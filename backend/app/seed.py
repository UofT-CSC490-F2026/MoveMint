"""Dev data: one patient, Margaret, with the three-exercise plan from frontend/src/mocks/today.js.

Run from the repo root after `alembic upgrade head`:   python -m backend.app.seed
Safe to run twice: it does nothing if Margaret already exists. Fictional person, not a real patient.
"""

from sqlalchemy import select

from .config import Settings
from .db import make_engine, make_sessionmaker
from .models import PlanItem, User, new_participant_id

MARGARET_PLAN = [
    {"exercise_id": "calf_raise", "target_reps": 10, "minutes": 2},
    {"exercise_id": "sit_to_stand", "target_reps": 10, "minutes": 3},
    {"exercise_id": "one_leg_stand", "target_seconds": 10, "minutes": 2},
]


def seed(db):
    """Returns Margaret's user row, creating her and her plan if needed."""
    existing = db.scalar(select(User).where(User.role == "patient", User.first_name == "Margaret"))
    if existing is not None:
        return existing
    margaret = User(role="patient", first_name="Margaret", participant_id=new_participant_id())
    db.add(margaret)
    db.flush()
    for position, item in enumerate(MARGARET_PLAN):
        db.add(PlanItem(patient_id=margaret.id, position=position, **item))
    db.commit()
    return margaret


def main():
    with make_sessionmaker(make_engine(Settings.from_env().database_url))() as db:
        margaret = seed(db)
        print(f"Margaret: user {margaret.id}, participant_id {margaret.participant_id}")


if __name__ == "__main__":
    main()
