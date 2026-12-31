import json
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel, StringConstraints

from app import worker
from app.agent.kb import load_kb
from app.agent.loop import run_turn
from app.agent.types import Turn, TurnResult
from app.config import Settings, get_settings
from app.jobs.tools import TOOLS
from app.llm.gateway import DailyCapReached, ModelUnavailable, Trace
from app.release import current_release
from app.resume.profile import profile_for_prompt
from app.session import OptionalUser, Pool, User

router = APIRouter(prefix="/api")

HISTORY_LIMIT = 20
LEASE = "2 minutes"  # longer than a turn's 90 second limit

USAGE_COLUMNS = """
    coalesce(sum(input_tokens), 0)::int    AS input_tokens,
    coalesce(sum(cached_tokens), 0)::int   AS cached_tokens,
    coalesce(sum(output_tokens), 0)::int   AS output_tokens,
    coalesce(sum(thinking_tokens), 0)::int AS thinking_tokens,
    coalesce(sum(cost_usd), 0)::float8     AS cost_usd,
    coalesce(sum(latency_ms), 0)::int      AS latency_ms,
    count(*)::int                          AS calls
"""

MESSAGES_SQL = """
    SELECT id, role, text, client_message_id, reply_to, outcome, verification, sections, cards,
           release_id, created_at
    FROM messages
"""


class NewMessage(BaseModel):
    conversation_id: UUID
    client_message_id: UUID
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


@router.get("/conversations")
def list_conversations(user_id: OptionalUser, pool: Pool) -> list[dict[str, Any]]:
    with pool.connection() as conn:
        return conn.execute(
            """SELECT c.id, c.title, c.updated_at, last.text AS last_message
               FROM conversations c
               LEFT JOIN LATERAL (
                   SELECT left(text, 120) AS text FROM messages
                   WHERE conversation_id = c.id ORDER BY created_at DESC LIMIT 1
               ) last ON true
               WHERE c.user_id = %s ORDER BY c.updated_at DESC LIMIT 100""",
            (user_id,),
        ).fetchall()


@router.get("/conversations/{conversation_id}/messages")
def list_messages(conversation_id: UUID, user_id: OptionalUser, pool: Pool) -> list[dict[str, Any]]:
    with pool.connection() as conn:
        require_owner(conn, conversation_id, user_id)
        rows = conn.execute(
            MESSAGES_SQL + "WHERE conversation_id = %s ORDER BY created_at", (conversation_id,)
        ).fetchall()
        return with_details(conn, rows)


@router.get("/conversations/{conversation_id}/usage")
def conversation_usage(conversation_id: UUID, user_id: OptionalUser, pool: Pool) -> dict[str, Any]:
    with pool.connection() as conn:
        require_owner(conn, conversation_id, user_id)
        return _usage(conn, "conversation_id", conversation_id)


@router.post("/messages")
def send_message(body: NewMessage, user_id: User, pool: Pool, request: Request) -> dict[str, Any]:
    """Save a message and answer it. Safe to repeat with the same client_message_id."""
    settings = get_settings()
    with pool.connection() as conn:
        message_id, saved_reply = _accept(conn, body, user_id, settings)
        if saved_reply:
            return with_details(conn, [saved_reply])[0]
        turn = _prepare(conn, body, message_id, user_id, settings, request)

    # No database connection is held while the model thinks.
    try:
        result = run_turn(turn)
        with pool.connection() as conn:
            reply = _save_reply(conn, turn, result)
    except DailyCapReached as error:
        raise HTTPException(
            503, "The assistant has reached its limit for today. Please come back tomorrow."
        ) from error
    except ModelUnavailable as error:
        raise HTTPException(
            503, "The assistant is busy right now. Please try again in a moment."
        ) from error
    finally:
        with pool.connection() as conn:
            conn.execute(
                "UPDATE conversations SET busy_until = NULL WHERE id = %s", (body.conversation_id,)
            )
    worker.wake()
    return reply


def _accept(
    conn: Connection, body: NewMessage, user_id: UUID, settings: Settings
) -> tuple[UUID, dict[str, Any] | None]:
    """Take the chat's lease and save the message, or find the reply it already has."""
    conn.execute(
        """INSERT INTO conversations (id, user_id, title) VALUES (%s, %s, %s)
           ON CONFLICT (id) DO NOTHING""",
        (body.conversation_id, user_id, _title(body.text)),
    )
    require_owner(conn, body.conversation_id, user_id)

    message = conn.execute(
        "SELECT id FROM messages WHERE conversation_id = %s AND client_message_id = %s",
        (body.conversation_id, body.client_message_id),
    ).fetchone()
    if message:
        reply = conn.execute(MESSAGES_SQL + "WHERE reply_to = %s", (message["id"],)).fetchone()
        if reply:
            return message["id"], reply

    check_user_limits(conn, user_id, settings)
    leased = conn.execute(
        """UPDATE conversations SET busy_until = now() + %s::interval, updated_at = now()
           WHERE id = %s AND (busy_until IS NULL OR busy_until < now()) RETURNING id""",
        (LEASE, body.conversation_id),
    ).fetchone()
    if not leased:
        raise HTTPException(409, "Still answering your last message.")

    if not message:
        message = conn.execute(
            """INSERT INTO messages (conversation_id, role, text, client_message_id)
               VALUES (%s, 'user', %s, %s) RETURNING id""",
            (body.conversation_id, body.text, body.client_message_id),
        ).fetchone()
    return message["id"], None


def _prepare(
    conn: Connection,
    body: NewMessage,
    message_id: UUID,
    user_id: UUID,
    settings: Settings,
    request: Request,
) -> Turn:
    kb = load_kb()
    # Messages that never got a reply are left out, except the one being answered now.
    history = conn.execute(
        """SELECT role, text FROM messages m
           WHERE conversation_id = %s
             AND (role = 'assistant' OR id = %s
                  OR EXISTS (SELECT 1 FROM messages r WHERE r.reply_to = m.id))
           ORDER BY id = %s DESC, created_at DESC LIMIT %s""",
        (body.conversation_id, message_id, message_id, HISTORY_LIMIT),
    ).fetchall()
    return Turn(
        trace=Trace(
            trace_id=message_id,
            environment=settings.environment,
            conversation_id=body.conversation_id,
            release_id=current_release(conn, settings, kb, TOOLS),
        ),
        gateway=request.app.state.gateway,
        settings=settings,
        kb=kb,
        now=datetime.now(UTC),
        history=history[::-1],
        user_id=user_id,
        profile=profile_for_prompt(conn, user_id),
    )


def _save_reply(conn: Connection, turn: Turn, result: TurnResult) -> dict[str, Any]:
    reply = conn.execute(
        """INSERT INTO messages (conversation_id, role, text, reply_to, outcome, verification,
                                 sections, cards, release_id)
           VALUES (%s, 'assistant', %s, %s, %s, %s, %s, %s, %s) RETURNING *""",
        (
            turn.trace.conversation_id, result.text, turn.trace.trace_id, result.outcome,
            result.verification, result.sections, json.dumps(result.cards), turn.trace.release_id,
        ),
    ).fetchone()  # fmt: skip
    conn.execute(
        "INSERT INTO tasks (kind, payload) VALUES ('turn_analysis', %s)",
        (json.dumps({"message_id": str(turn.trace.trace_id)}),),
    )
    reply.pop("conversation_id")
    return with_details(conn, [reply])[0]


def _title(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= 60 else line[:59].rstrip() + "…"


def require_owner(conn: Connection, conversation_id: UUID, user_id: UUID | None) -> None:
    # The same answer for "not yours" and "doesn't exist", so ids can't be probed.
    row = conn.execute(
        "SELECT 1 FROM conversations WHERE id = %s AND user_id = %s", (conversation_id, user_id)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Conversation not found.")


def check_user_limits(conn: Connection, user_id: UUID, settings: Settings) -> None:
    sent = conn.execute(
        """SELECT count(*) FILTER (WHERE m.created_at > now() - interval '1 minute') AS minute,
                  count(*) AS day
           FROM messages m JOIN conversations c ON c.id = m.conversation_id
           WHERE c.user_id = %s AND m.role = 'user' AND m.created_at > now() - interval '1 day'""",
        (user_id,),
    ).fetchone()
    if sent["minute"] >= settings.user_messages_per_minute:
        raise HTTPException(429, "You're sending messages quickly. Please wait a minute.")
    if sent["day"] >= settings.user_messages_per_day:
        raise HTTPException(429, "You've reached today's message limit. Please come back tomorrow.")


def _usage(conn: Connection, column: str, value: UUID) -> dict[str, Any]:
    """Totals plus one row per stage. column is a fixed name from this file, never user input."""
    stages = conn.execute(
        f"SELECT stage, {USAGE_COLUMNS} FROM spans WHERE {column} = %s GROUP BY stage ORDER BY stage",
        (value,),
    ).fetchall()
    total = conn.execute(
        f"SELECT {USAGE_COLUMNS} FROM spans WHERE {column} = %s", (value,)
    ).fetchone()
    return {**total, "stages": stages}


def with_details(conn: Connection, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add section titles, token use and the person's own rating to each reply."""
    titles = load_kb().sections
    ratings = {
        row["message_id"]: row["label"]
        for row in conn.execute(
            "SELECT message_id, label FROM feedback WHERE source = 'human' AND message_id = ANY(%s)",
            ([message["id"] for message in messages],),
        )
    }
    for message in messages:
        message["sections"] = [{"id": s, "title": titles.get(s, "")} for s in message["sections"]]
        message["feedback"] = ratings.get(message["id"])
        message["usage"] = (
            _usage(conn, "trace_id", message["reply_to"]) if message["reply_to"] else None
        )
    return messages
