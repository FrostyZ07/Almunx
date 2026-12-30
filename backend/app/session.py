"""Anonymous users, recognised by a random secret in a cookie."""

import hashlib
import secrets
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response
from psycopg_pool import ConnectionPool

from app.config import get_settings

COOKIE = "alumnx_session"
ONE_YEAR_S = 365 * 24 * 60 * 60


def get_pool(request: Request) -> ConnectionPool:
    if request.app.state.pool is None:
        raise HTTPException(503, "The database isn't set up.")
    return request.app.state.pool


Pool = Annotated[ConnectionPool, Depends(get_pool)]


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def optional_user(request: Request, pool: Pool) -> UUID | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with pool.connection() as conn:
        row = conn.execute("SELECT id FROM users WHERE token_hash = %s", (_hash(token),)).fetchone()
    return row["id"] if row else None


def ensure_user(
    request: Request, pool: Pool, user_id: Annotated[UUID | None, Depends(optional_user)]
) -> UUID:
    """For routes that save something: creates the user on their first action."""
    if user_id:
        return user_id
    token = secrets.token_urlsafe(32)
    with pool.connection() as conn:
        row = conn.execute(
            "INSERT INTO users (token_hash) VALUES (%s) RETURNING id", (_hash(token),)
        ).fetchone()
    request.state.new_session = token
    return row["id"]


def set_session_cookie(request: Request, response: Response) -> None:
    """Called by middleware, because FastAPI drops a route's cookies when the route fails.

    Without this, a person whose first message failed would lose that chat.
    """
    token = getattr(request.state, "new_session", None)
    if token:
        response.set_cookie(
            COOKIE,
            token,
            max_age=ONE_YEAR_S,
            httponly=True,
            samesite="lax",
            secure=get_settings().environment == "production",
        )


OptionalUser = Annotated[UUID | None, Depends(optional_user)]
User = Annotated[UUID, Depends(ensure_user)]
