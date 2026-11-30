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
from sqlalchemy import create_engine, make_url, select, text
from sqlalchemy.exc import OperationalError

from data_pipeline.shared.config import FrontendConfig
from backend.app.config import Settings
from backend.app.db import Base, make_engine, make_sessionmaker
from backend.app.dev_auth import issue_token
from backend.app.main import create_app
from backend.app.models import Baseline, CareTeamMember, Clinic, ClinicMember, Patient, User, new_participant_id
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


@pytest.fixture(scope="session")
def dev_keys(tmp_path_factory):
    return tmp_path_factory.mktemp("dev-keys")


@pytest.fixture
def settings(dev_keys):
    return Settings(database_url=TEST_DATABASE_URL, frontend_config=None, auth_mode="dev", dev_keys_dir=dev_keys)


@pytest.fixture
def make_token(dev_keys):
    """make_token(sub, **options) -> a dev access token (see dev_auth.issue_token)."""
    return lambda sub, **options: issue_token(dev_keys, sub, **options)


@pytest.fixture
def bearer(make_token):
    return lambda sub, **options: {"Authorization": f"Bearer {make_token(sub, **options)}"}


@pytest.fixture
def app(settings, data_dirs, engine):
    return create_app(settings, SessionProcessor(data_dirs), engine)


@pytest.fixture
def client(app):
    """Not signed in."""
    return TestClient(app)


# A timed hold, for tests only: the registry (exercises/*.json) has no hold exercise, but plans, results
# and trends still support them. Use it with pytestmark = pytest.mark.usefixtures("hold_exercise").
BALANCE_HOLD = {"id": "balance_hold", "name": "Balance hold", "bodyArea": "lower", "kind": "hold", "sides": "each",
                "positions": ["standing_with_support", "standing"], "loads": False,
                "defaultTarget": {"seconds": 10}, "instructions": "Hold the chair and balance.", "camera": None}


@pytest.fixture
def hold_exercise(monkeypatch):
    from backend.app import exercises

    monkeypatch.setitem(exercises.EXERCISES, "balance_hold", BALANCE_HOLD)


@pytest.fixture
def patient(db):
    user = User(role="patient", first_name="Ada", cognito_sub="sub-ada", participant_id=new_participant_id())
    db.add(user)
    db.commit()
    return user


TEST_CLINIC = "Test clinic"


def join_clinic(db, user, role="clinician", clinic=None):
    """Make `user` an active member of `clinic` (by default the shared test clinic, made on first use)."""
    if clinic is None:
        clinic = db.scalar(select(Clinic).where(Clinic.name == TEST_CLINIC))
        if clinic is None:
            clinic = Clinic(name=TEST_CLINIC)
            db.add(clinic)
            db.flush()
    db.add(ClinicMember(clinic_id=clinic.id, user_id=user.id, role=role))
    db.flush()
    return clinic


def make_clinician(db, first_name, cognito_sub=None, role="clinician", clinic=None):
    """A clinician in the test clinic (or `clinic`), as a regular clinician unless role="head"."""
    user = User(role="clinician", first_name=first_name, cognito_sub=cognito_sub)
    db.add(user)
    db.flush()
    join_clinic(db, user, role, clinic)
    db.commit()
    return user


def clinic_of(db, user):
    """The id of the clinic `user` is an active member of."""
    return db.scalar(select(ClinicMember.clinic_id).where(ClinicMember.user_id == user.id,
                                                          ClinicMember.removed_at.is_(None)))


def assign(db, patient_id, clinician_id, access="full", main=True):
    """Put a clinician on a patient's care team (as main clinician by default). Tests that make a Patient
    row with clinician_id call this too, as access.py keeps the two equal."""
    db.add(CareTeamMember(patient_id=patient_id, clinician_id=clinician_id, access=access, is_main=main))
    db.flush()


@pytest.fixture
def clinician(db):
    """Lee: a regular clinician (not a head) in the test clinic."""
    return make_clinician(db, "Lee", "sub-lee")


@pytest.fixture
def patient_client(app, patient, bearer):
    return TestClient(app, headers=bearer(patient.cognito_sub))


@pytest.fixture
def clinician_client(app, clinician, bearer):
    return TestClient(app, headers=bearer(clinician.cognito_sub))


def introduce(db, user, *exercise_ids):
    """Unlock exercises for a patient, as if introduced before any test day ("carried_over" counts from
    the start, so adherence over earlier days is unchanged)."""
    for exercise_id in exercise_ids:
        db.add(Baseline(patient_id=user.id, exercise_id=exercise_id, method="carried_over"))
    db.commit()
