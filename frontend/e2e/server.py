"""The e2e backend: a fresh movemint_e2e database, signing keys for the fake Cognito, then uvicorn.

Started by playwright.config.js with the settings in e2e/env.js (DATABASE_URL, COGNITO_JWKS_FILE...).
The key pair is the dev stand-in's (backend/app/dev_auth.py), written to e2e/.keys/: the backend trusts
jwks.json, and fake-cognito.js signs tokens with private.pem.
"""

import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, make_url, text  # noqa: E402
from sqlalchemy.exc import ProgrammingError  # noqa: E402

from backend.app.core.paths import ALEMBIC_INI  # noqa: E402
from backend.app.db import make_engine, make_sessionmaker  # noqa: E402
from backend.app.dev_auth import dev_jwks  # noqa: E402
from backend.app.seed import seed  # noqa: E402


def reset_database(url):
    """An empty movemint_e2e (created if missing and allowed), migrated and seeded."""
    url = make_url(url)
    if not url.database.endswith("_e2e"):
        sys.exit(f"Refusing to reset {url.database}: the e2e database's name ends in _e2e")
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        if not connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}):
            try:
                connection.execute(text(f'CREATE DATABASE "{url.database}"'))
            except ProgrammingError:
                sys.exit(f"Can't create {url.database}: as a superuser, run CREATE DATABASE "
                         f'"{url.database}" OWNER "{url.username}"')
    admin.dispose()
    engine = create_engine(url, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    full_url = url.render_as_string(hide_password=False)
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("sqlalchemy.url", full_url.replace("%", "%%"))
    command.upgrade(config, "head")
    with make_sessionmaker(make_engine(full_url))() as db:
        seed(db)


def main():
    jwks_file = Path(os.environ["COGNITO_JWKS_FILE"])
    jwks_file.write_text(json.dumps(dev_jwks(jwks_file.parent)), encoding="utf-8")
    reset_database(os.environ["DATABASE_URL"])
    port = sys.argv[1] if len(sys.argv) > 1 else "8010"
    os.chdir(ROOT)
    os.execvp(sys.executable, [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--port", port])


if __name__ == "__main__":
    main()
