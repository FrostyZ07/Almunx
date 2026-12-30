from fastapi.testclient import TestClient

from app.main import app


def test_healthz_works_without_a_database(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("health check touched the database")

    monkeypatch.setattr("psycopg.connect", refuse)
    monkeypatch.setattr("psycopg_pool.ConnectionPool.connection", refuse)
    client = TestClient(app)  # without "with", so startup does not open a pool
    for path in ("/healthz", "/api/healthz"):
        assert client.get(path).json() == {"status": "ok"}


def test_replies_are_never_cached():
    client = TestClient(app)
    for path in ("/api/healthz", "/api/missing"):
        assert "no-store" in client.get(path).headers["cache-control"]
