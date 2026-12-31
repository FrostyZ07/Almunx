import os
import uuid

import psycopg
import pytest
from dotenv import dotenv_values
from psycopg.conninfo import make_conninfo

from app.config import ROOT
from app.migrate import migrate

URL = os.environ.get("TEST_DATABASE_URL") or dotenv_values(ROOT / ".env").get("TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
def test_migrations_apply_once():
    schema = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            url = make_conninfo(URL, options=f"-csearch_path={schema}")
            assert "001_tasks.sql" in migrate(url)
            assert migrate(url) == []
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")
