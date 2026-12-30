import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from psycopg import Connection
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from app.config import get_settings
from app.llm.gateway import DailyCapReached, Gateway, ModelUnavailable, Trace
from app.resume.profile import Preferences, Profile, extract_profile
from app.resume.read import MAX_BYTES, ResumeError, read_resume
from app.routes.chat import check_user_limits, require_owner
from app.session import OptionalUser, Pool, User

router = APIRouter(prefix="/api/resume")

SAMPLE = Path(__file__).resolve().parents[1] / "resume" / "sample_resume.pdf"

REPLY = (
    "Thanks, I've read your resume and saved a short profile of your skills, experience and "
    "education. I haven't kept the file or your contact details.\n\n"
    "Use the 📎 button to see the profile, say what you're looking for, or delete it."
)


class ChatIds(BaseModel):
    conversation_id: UUID
    client_message_id: UUID


@router.get("")
def get_resume(user_id: OptionalUser, pool: Pool) -> dict[str, Any]:
    with pool.connection() as conn:
        return _state(conn, user_id)


@router.post("")
async def upload_resume(
    ids: Annotated[ChatIds, Depends()], user_id: User, pool: Pool, request: Request
) -> dict[str, Any]:
    """The request body is the file itself.

    A normal form upload would be written to a temporary file on disk, and we promise not to
    save resumes. This also lets us stop reading as soon as a file is too big.
    """
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "That file is over 5 MB. Please upload a smaller one.")
    return await run_in_threadpool(
        _process, pool, request.app.state.gateway, user_id, ids, bytes(data), "Resume uploaded"
    )


@router.post("/sample")
def use_sample(ids: ChatIds, user_id: User, pool: Pool, request: Request) -> dict[str, Any]:
    """Run the full flow with a made-up resume."""
    gateway = request.app.state.gateway
    return _process(pool, gateway, user_id, ids, SAMPLE.read_bytes(), "Sample resume used")


@router.put("/preferences")
def save_preferences(preferences: Preferences, user_id: User, pool: Pool) -> dict[str, Any]:
    with pool.connection() as conn:
        conn.execute(
            "UPDATE users SET preferences = %s WHERE id = %s",
            (preferences.model_dump_json(), user_id),
        )
        return _state(conn, user_id)


@router.delete("")
def delete_resume(user_id: OptionalUser, pool: Pool) -> dict[str, Any]:
    with pool.connection() as conn:
        conn.execute(
            "UPDATE users SET profile = NULL, preferences = NULL WHERE id = %s", (user_id,)
        )
        return _state(conn, user_id)


def _state(conn: Connection, user_id: UUID | None) -> dict[str, Any]:
    row = conn.execute(
        "SELECT profile, preferences FROM users WHERE id = %s", (user_id,)
    ).fetchone()
    saved = row or {"profile": None, "preferences": None}
    return {**saved, "free_tier": get_settings().gemini_free_tier}


def _process(
    pool: ConnectionPool,
    gateway: Gateway,
    user_id: UUID,
    ids: ChatIds,
    data: bytes,
    label: str,
) -> dict[str, Any]:
    settings = get_settings()
    with pool.connection() as conn:
        exists = conn.execute(
            "SELECT 1 FROM conversations WHERE id = %s", (ids.conversation_id,)
        ).fetchone()
        if exists:
            require_owner(conn, ids.conversation_id, user_id)
            if _already_saved(conn, ids):
                return _state(conn, user_id)
        check_user_limits(conn, user_id, settings)

    try:
        kind, text = read_resume(data)
    except ResumeError as error:
        raise HTTPException(422, str(error)) from error
    del data

    now = datetime.now(UTC)
    trace = Trace(trace_id=uuid4(), environment=settings.environment)
    try:
        profile = extract_profile(gateway, settings, trace, text, now)
    except DailyCapReached as error:
        raise HTTPException(
            503, "The assistant has reached its limit for today. Please come back tomorrow."
        ) from error
    except ModelUnavailable as error:
        raise HTTPException(
            503, "I couldn't read your resume just now. Please try again in a moment."
        ) from error

    with pool.connection() as conn:
        _save(conn, user_id, ids, trace, profile, f"📄 {label} ({kind})")
        return _state(conn, user_id)


def _already_saved(conn: Connection, ids: ChatIds) -> bool:
    row = conn.execute(
        "SELECT 1 FROM messages WHERE conversation_id = %s AND client_message_id = %s",
        (ids.conversation_id, ids.client_message_id),
    ).fetchone()
    return row is not None


def _save(
    conn: Connection, user_id: UUID, ids: ChatIds, trace: Trace, profile: Profile, note: str
) -> None:
    """Save the profile and show the upload in the chat.

    The chat holds no resume details, not even the file name, so deleting the profile really
    removes them. A failed upload saves nothing here.
    """
    conn.execute(
        """INSERT INTO conversations (id, user_id, title) VALUES (%s, %s, 'Resume')
           ON CONFLICT (id) DO UPDATE SET updated_at = now()""",
        (ids.conversation_id, user_id),
    )
    require_owner(conn, ids.conversation_id, user_id)
    message = conn.execute(
        """INSERT INTO messages (id, conversation_id, role, text, client_message_id)
           VALUES (%s, %s, 'user', %s, %s)
           ON CONFLICT (conversation_id, client_message_id) DO NOTHING RETURNING id""",
        (trace.trace_id, ids.conversation_id, note, ids.client_message_id),
    ).fetchone()
    if message is None:
        return  # the same upload was sent twice at once, and the other copy finished first
    conn.execute(
        """INSERT INTO messages (conversation_id, role, text, reply_to, outcome, verification)
           VALUES (%s, 'assistant', %s, %s, 'answered', 'skipped')""",
        (ids.conversation_id, REPLY, trace.trace_id),
    )
    conn.execute(
        "UPDATE spans SET conversation_id = %s WHERE trace_id = %s",
        (ids.conversation_id, trace.trace_id),
    )
    conn.execute(
        "UPDATE users SET profile = %s WHERE id = %s",
        (json.dumps(profile.model_dump()), user_id),
    )
