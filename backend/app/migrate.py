"""Apply numbered SQL files once each. Run with: python -m app.migrate"""

import sys
from pathlib import Path

import psycopg

from app.config import get_settings

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
LOCK_ID = 7_261_001


def migrate(url: str, folder: Path = MIGRATIONS) -> list[str]:
    """Apply pending files in name order, all in one transaction, and return their names."""
    applied = []
    with psycopg.connect(url) as conn:
        # Two copies starting together must not both apply the same file.
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
        conn.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                   name text PRIMARY KEY,
                   applied_at timestamptz NOT NULL DEFAULT now()
               )"""
        )
        done = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(folder.glob("*.sql")):
            if path.name in done:
                continue
            conn.execute(path.read_bytes())
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            applied.append(path.name)
    return applied


if __name__ == "__main__":
    database_url = get_settings().database_url.get_secret_value()
    if not database_url:
        sys.exit("DATABASE_URL is not set")
    print("Applied:", migrate(database_url) or "nothing new")
