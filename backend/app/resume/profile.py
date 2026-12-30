"""Batch 3 owns this file."""

from uuid import UUID

from psycopg import Connection


def profile_for_prompt(conn: Connection, user_id: UUID) -> str | None:
    """The user's saved resume profile and preferences as short text, or None."""
    return None
