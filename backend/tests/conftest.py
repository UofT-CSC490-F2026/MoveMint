import pytest
from fastapi.testclient import TestClient

from a2.pipelines.shared.config import FrontendConfig
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.sessions import SessionProcessor


@pytest.fixture
def data_dirs(tmp_path):
    return FrontendConfig(str(tmp_path / "landing"), str(tmp_path / "silver"), str(tmp_path / "gold"))


@pytest.fixture
def app(data_dirs):
    settings = Settings(database_url="postgresql+psycopg://test@localhost/test", frontend_config=None)
    return create_app(settings, SessionProcessor(data_dirs))


@pytest.fixture
def client(app):
    return TestClient(app)
