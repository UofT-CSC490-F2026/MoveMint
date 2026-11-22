"""Settings from environment variables, so the same code runs locally and on Lambda."""

from dataclasses import dataclass
import os
from pathlib import Path

from a2.pipelines.shared.config import LOCAL_CONFIG

# Matches backend/docker-compose.yml. Lambda gets the real value from its environment.
LOCAL_DATABASE_URL = "postgresql+psycopg://movemint:movemint@localhost:5432/movemint"


@dataclass(frozen=True)
class Settings:
    database_url: str
    # .env file with FRONTEND_LANDING_URI / FRONTEND_SILVER_URI / FRONTEND_GOLD_URI.
    # Those variables can also be set directly in the environment, which wins over the file.
    frontend_config: Path | None

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        config = env.get("FRONTEND_CONFIG")
        if config is None:
            frontend_config = LOCAL_CONFIG
        elif config.strip().lower() in ("", "none"):
            frontend_config = None  # environment variables only (e.g. on Lambda)
        else:
            frontend_config = Path(config)
        return cls(database_url=env.get("DATABASE_URL", LOCAL_DATABASE_URL), frontend_config=frontend_config)
