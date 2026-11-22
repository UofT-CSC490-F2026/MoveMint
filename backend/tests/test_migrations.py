from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from backend.app.db import Base

from .conftest import migrate

APP_TABLES = {"users", "referral_codes", "plan_items", "exercise_results", "unwell_reports", "sessions"}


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
