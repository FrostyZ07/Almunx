import os
import uuid
from pathlib import Path

import psycopg
import pytest
from fake_gemini import FakeGemini
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from app.config import get_settings
from app.db import create_pool
from app.llm import gateway as gateway_module
from app.llm.gateway import Gateway
from app.main import app
from app.migrate import migrate


@pytest.fixture(scope="session")
def postgres_url():
    """TEST_DATABASE_URL if set, otherwise a private Postgres that pgserver starts."""
    if url := os.environ.get("TEST_DATABASE_URL"):
        yield url
        return
    import pgserver

    server = pgserver.get_server(Path(__file__).parents[1] / ".pgdata", cleanup_mode="stop")
    yield server.get_uri()
    server.cleanup()


@pytest.fixture
def empty_schema(postgres_url):
    """A connection string that sees only a new, empty schema."""
    schema = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(postgres_url, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        yield make_conninfo(postgres_url, options=f"-csearch_path={schema}")
        conn.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def pool(empty_schema):
    migrate(empty_schema)
    with create_pool(empty_schema) as pool:
        yield pool


@pytest.fixture
def gemini():
    return FakeGemini()


@pytest.fixture
def gateway(pool, gemini, monkeypatch):
    monkeypatch.setattr(gateway_module, "RETRY_DELAY_S", 0)
    return Gateway(gemini.client(), pool, daily_cap=100)


@pytest.fixture
def settings(monkeypatch):
    settings = get_settings().model_copy(
        update={"environment": "local", "user_messages_per_minute": 50, "user_messages_per_day": 50}
    )
    monkeypatch.setattr("app.routes.chat.get_settings", lambda: settings)
    monkeypatch.setattr("app.session.get_settings", lambda: settings)
    return settings


@pytest.fixture
def new_browser(pool, gateway, settings):
    """Makes clients with separate cookies, like separate people."""
    app.state.pool = pool
    app.state.gateway = gateway
    yield lambda: TestClient(app)
    app.state.pool = None
