from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from backend.app.db import Base

from .conftest import migrate

APP_TABLES = {"users", "patients", "referral_codes", "plan_items", "exercise_results", "unwell_reports", "sessions",
              "baselines"}


def test_upgrade_creates_every_table(engine):
    assert APP_TABLES <= set(inspect(engine).get_table_names())


def test_downgrade_and_upgrade_again(engine):
    migrate(engine, "base")
    assert not APP_TABLES & set(inspect(engine).get_table_names())
    migrate(engine, "head")
    assert APP_TABLES <= set(inspect(engine).get_table_names())


def test_models_match_migrations(engine):
    """Fails when a model changes without a new migration (run: alembic revision --autogenerate)."""
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection, opts={"compare_type": True}),
                                Base.metadata)
    assert diff == []


def test_0002_backfills_existing_patients(engine):
    """Patients who signed up before the patients table get a row, linked to their code's clinician."""
    from datetime import datetime, timedelta, timezone
    import uuid

    from alembic import command
    from sqlalchemy import text

    from .conftest import alembic_config

    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0001")
    users = {"lee": uuid.uuid4(), "ada": uuid.uuid4(), "bo": uuid.uuid4()}
    is_sqlite = engine.dialect.name == "sqlite"
    key = (lambda u: u.hex) if is_sqlite else (lambda u: u)
    with engine.begin() as connection:
        insert = text("INSERT INTO users (id, role, participant_id, first_name) VALUES (:id, :role, :pid, :name)")
        connection.execute(insert, {"id": key(users["lee"]), "role": "clinician", "pid": None, "name": "Lee"})
        connection.execute(insert, {"id": key(users["ada"]), "role": "patient", "pid": "pada000000000000", "name": "Ada"})
        connection.execute(insert, {"id": key(users["bo"]), "role": "patient", "pid": "pbo0000000000000", "name": "Bo"})
        connection.execute(text("INSERT INTO referral_codes (code, clinician_id, patient_id, expires_at, redeemed_at) "
                                "VALUES ('ABCD2345', :lee, :ada, :later, :now)"),
                           {"lee": key(users["lee"]), "ada": key(users["ada"]),
                            "later": datetime.now(timezone.utc) + timedelta(days=1), "now": datetime.now(timezone.utc)})
    migrate(engine, "head")
    with engine.connect() as connection:
        rows = dict(connection.execute(text("SELECT user_id, clinician_id FROM patients")).all())
    norm = lambda value: value if isinstance(value, uuid.UUID) else (uuid.UUID(value) if value else None)  # noqa: E731
    rows = {norm(k): norm(v) for k, v in rows.items()}
    assert rows == {users["ada"]: users["lee"], users["bo"]: None}


def test_0005_carries_over_exercises_already_done(engine):
    """Patients already doing an exercise get a carried_over baseline, so their plan doesn't lock."""
    import uuid

    from alembic import command
    from sqlalchemy import text

    from .conftest import alembic_config

    with engine.begin() as connection:
        command.downgrade(alembic_config(connection), "0004")
    ada = uuid.uuid4()
    key = ada.hex if engine.dialect.name == "sqlite" else ada
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO users (id, role, participant_id, first_name) "
                                "VALUES (:id, 'patient', 'pada000000000000', 'Ada')"), {"id": key})
        for exercise in ("calf_raise", "calf_raise", "one_leg_stand"):
            connection.execute(text("INSERT INTO exercise_results (patient_id, exercise_id, kind, mode, sides, stopped_early) "
                                    "VALUES (:id, :exercise, 'reps', 'manual', '[]', false)"),
                               {"id": key, "exercise": exercise})
    migrate(engine, "head")
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT exercise_id, method FROM baselines ORDER BY exercise_id")).all()
    assert [tuple(row) for row in rows] == [("calf_raise", "carried_over"), ("one_leg_stand", "carried_over")]
