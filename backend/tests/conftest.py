"""Tests run against a real database: TEST_DATABASE_URL, by default a movemint_test database in the
docker-compose Postgres (created here if missing). The schema is built by the Alembic migrations,
not by create_all, so the tests also check the migrations. Tables are emptied after every test.

    docker compose -f backend/docker-compose.yml up -d
    pytest backend
"""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import OperationalError

from a2.pipelines.shared.config import FrontendConfig
from backend.app.config import Settings
from backend.app.db import Base, make_engine, make_sessionmaker
from backend.app.main import create_app
from backend.app.sessions import SessionProcessor

BACKEND = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://movemint:movemint@localhost:5432/movemint_test")


def _ensure_postgres_database(url):
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            exists = connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = :name"),
                                       {"name": url.database})
            if not exists:
                connection.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        admin.dispose()


def alembic_config(connection):
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["connection"] = connection
    config.attributes["configure_logger"] = False
    return config


def migrate(engine, revision="head"):
    with engine.begin() as connection:
        if revision == "base":
            command.downgrade(alembic_config(connection), "base")
        else:
            command.upgrade(alembic_config(connection), revision)


@pytest.fixture(scope="session")
def engine():
    url = make_url(TEST_DATABASE_URL)
    try:
        if url.get_backend_name() == "postgresql":
            _ensure_postgres_database(url)
        engine = make_engine(url)
        engine.connect().close()
    except OperationalError as exc:
        pytest.exit(f"Can't reach the test database {url.render_as_string(hide_password=True)}.\n"
                    "Start it with: docker compose -f backend/docker-compose.yml up -d\n"
                    f"({exc.orig})", returncode=1)
    migrate(engine, "base")   # start from nothing, even if an earlier run stopped halfway
    migrate(engine, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine):
    with make_sessionmaker(engine)() as session:
        yield session


@pytest.fixture(autouse=True)
def empty_tables(request):
    yield
    if "engine" in request.fixturenames:
        engine = request.getfixturevalue("engine")
        with engine.begin() as connection:
            for table in reversed(Base.metadata.sorted_tables):
                connection.execute(table.delete())


@pytest.fixture
def data_dirs(tmp_path):
    return FrontendConfig(str(tmp_path / "landing"), str(tmp_path / "silver"), str(tmp_path / "gold"))


@pytest.fixture
def settings():
    return Settings(database_url=TEST_DATABASE_URL, frontend_config=None)


@pytest.fixture
def app(settings, data_dirs, engine):
    return create_app(settings, SessionProcessor(data_dirs), engine)


@pytest.fixture
def client(app):
    return TestClient(app)
