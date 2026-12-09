"""Shared pytest fixtures for isolated backend testing."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def client(tmp_path: Path):
    """Provide a FastAPI TestClient backed by an isolated temporary SQLite database."""
    db_file = tmp_path / "test_jarvis.db"
    log_file = tmp_path / "test_jarvis.log"

    test_settings = Settings(
        APP_NAME="JARVIS-Test",
        APP_ENV="test",
        APP_VERSION="0.1.0-test",
        DEBUG=True,
        LOG_LEVEL="INFO",
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        CORS_ORIGINS="http://localhost:5173",
    )
    app = create_app(settings_override=test_settings)
    with TestClient(app) as test_client:
        yield test_client
