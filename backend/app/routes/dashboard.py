"""The Alumnx team's dashboard. Every route except sign-in needs the passcode cookie."""

import hashlib
import hmac
import threading
import time
from collections import deque
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.config import get_settings
from app.feedback.review import open_items
from app.routes.chat import MESSAGES_SQL, USAGE_COLUMNS, with_details
from app.session import Pool

COOKIE = "alumnx_staff"
SIGNED_IN_S = 12 * 60 * 60
WRONG_LIMIT = 20
WRONG_WINDOW_S = 15 * 60

_wrong: deque[float] = deque()
_wrong_lock = threading.Lock()


def _signature(passcode: str, expires: str) -> str:
    return hmac.new(passcode.encode(), expires.encode(), hashlib.sha256).hexdigest()


def require_staff(alumnx_staff: Annotated[str | None, Cookie()] = None) -> None:
    """The cookie is signed with the passcode, so changing the passcode signs everyone out."""
    passcode = get_settings().dashboard_passcode.get_secret_value()
    expires, _, signature = (alumnx_staff or "").partition(".")
    valid = (
        passcode
        and expires.isascii()
        and expires.isdigit()
        and hmac.compare_digest(signature.encode(), _signature(passcode, expires).encode())
        and int(expires) > time.time()
    )
    if not valid:
        raise HTTPException(401, "Please enter the passcode.")


sign_in_router = APIRouter(prefix="/api/dashboard")
staff_router = APIRouter(prefix="/api/dashboard", dependencies=[Depends(require_staff)])

Days = Annotated[int, Query(ge=1, le=365)]
SINCE = "created_at > now() - make_interval(days => %(days)s)"
INDIA_DAY = "(created_at AT TIME ZONE interval '5 hours 30 minutes')::date"


class SignIn(BaseModel):
    passcode: Annotated[str, Field(max_length=200)]


@sign_in_router.post("/session")
def sign_in(body: SignIn, response: Response) -> dict[str, bool]:
    settings = get_settings()
    passcode = settings.dashboard_passcode.get_secret_value()
    if not passcode:
        raise HTTPException(503, "The dashboard passcode isn't set up.")
    with _wrong_lock:
        while _wrong and _wrong[0] < time.monotonic() - WRONG_WINDOW_S:
            _wrong.popleft()
        if len(_wrong) >= WRONG_LIMIT:
            raise HTTPException(429, "Too many wrong passcodes. Please wait 15 minutes.")
        if not hmac.compare_digest(body.passcode.encode(), passcode.encode()):
            _wrong.append(time.monotonic())
            raise HTTPException(401, "That passcode isn't right.")
    expires = str(int(time.time()) + SIGNED_IN_S)
    response.set_cookie(
        COOKIE,
        f"{expires}.{_signature(passcode, expires)}",
        max_age=SIGNED_IN_S,
        path="/api/dashboard",
        httponly=True,
        samesite="strict",
        secure=settings.environment == "production",
    )
    return {"signed_in": True}


@staff_router.get("/overview")
def overview(pool: Pool, days: Days = 7) -> dict[str, Any]:
    at = {"days": days}
    with pool.connection() as conn:
        chats = conn.execute(
            f"""SELECT count(*)::int AS questions, count(DISTINCT conversation_id)::int AS chats
                FROM messages WHERE role = 'user' AND {SINCE}""",
            at,
        ).fetchone()
        usage = conn.execute(
            f"SELECT {USAGE_COLUMNS} FROM spans WHERE environment <> 'eval' AND {SINCE}", at
        ).fetchone()
        stages = conn.execute(
            f"""SELECT stage, {USAGE_COLUMNS} FROM spans
                WHERE environment <> 'eval' AND {SINCE} GROUP BY stage ORDER BY cost_usd DESC""",
            at,
        ).fetchall()
        daily = conn.execute(
            f"""SELECT {INDIA_DAY} AS day, count(*)::int AS questions
                FROM messages WHERE role = 'user' AND {SINCE} GROUP BY 1 ORDER BY 1""",
            at,
        ).fetchall()
        types = conn.execute(
            f"""SELECT coalesce(l.question_type, 'not_labelled') AS name, count(*)::int AS count
                FROM (SELECT id FROM messages WHERE role = 'user' AND {SINCE}) q
                LEFT JOIN question_labels l ON l.message_id = q.id GROUP BY 1 ORDER BY 2 DESC, 1""",
            at,
        ).fetchall()
        feelings = conn.execute(
            f"""SELECT f.source, f.label, count(*)::int AS count
                FROM (SELECT id FROM messages WHERE role = 'assistant' AND {SINCE}) r
                JOIN feedback f ON f.message_id = r.id GROUP BY 1, 2""",
            at,
        ).fetchall()
        both = conn.execute(
            f"""SELECT count(*)::int AS rated_by_both,
                       (count(*) FILTER (WHERE h.label = a.label))::int AS same
                FROM (SELECT id FROM messages WHERE role = 'assistant' AND {SINCE}) r
                JOIN feedback h ON h.message_id = r.id AND h.source = 'human'
                JOIN feedback a ON a.message_id = r.id AND a.source = 'ai'""",
            at,
        ).fetchone()
    sentiment = {
        source: {"happy": 0, "neutral": 0, "unhappy": 0}
        | {row["label"]: row["count"] for row in feelings if row["source"] == source}
        for source in ("human", "ai")
    }
    return {
        **chats, "usage": {**usage, "stages": stages}, "daily": daily, "question_types": types,
        "sentiment": sentiment, "agreement": both,
    }  # fmt: skip


@staff_router.get("/gaps")
def knowledge_gaps(pool: Pool, days: Days = 30) -> list[dict[str, Any]]:
    """Questions the Knowledge Base couldn't answer, most common type first."""
    with pool.connection() as conn:
        return conn.execute(
            f"""SELECT coalesce(l.question_type, 'not_labelled') AS question_type,
                       count(*)::int AS count,
                       (array_agg(q.text ORDER BY q.created_at DESC))[1:20] AS questions
                FROM (SELECT reply_to FROM messages WHERE outcome = 'not_in_kb' AND {SINCE}) r
                JOIN messages q ON q.id = r.reply_to
                LEFT JOIN question_labels l ON l.message_id = q.id
                GROUP BY 1 ORDER BY 2 DESC, 1""",
            {"days": days},
        ).fetchall()


@staff_router.get("/conversations")
def conversations(pool: Pool, days: Days = 7) -> list[dict[str, Any]]:
    with pool.connection() as conn:
        return conn.execute(
            """SELECT c.id, c.title, c.updated_at, m.questions, coalesce(s.cost, 0) AS cost_usd,
                      m.unhappy
               FROM conversations c
               CROSS JOIN LATERAL (
                   SELECT (count(*) FILTER (WHERE role = 'user'))::int AS questions,
                          (count(*) FILTER (WHERE f.label = 'unhappy'))::int AS unhappy
                   FROM messages LEFT JOIN feedback f
                        ON f.message_id = messages.id AND f.source = 'human'
                   WHERE conversation_id = c.id
               ) m
               LEFT JOIN LATERAL (
                   SELECT sum(cost_usd)::float8 AS cost FROM spans WHERE conversation_id = c.id
               ) s ON true
               WHERE c.updated_at > now() - make_interval(days => %s)
               ORDER BY c.updated_at DESC LIMIT 200""",
            (days,),
        ).fetchall()


@staff_router.get("/conversations/{conversation_id}")
def conversation(conversation_id: UUID, pool: Pool) -> list[dict[str, Any]]:
    """One chat, with both kinds of feedback on each reply."""
    with pool.connection() as conn:
        messages = with_details(
            conn,
            conn.execute(
                MESSAGES_SQL + "WHERE conversation_id = %s ORDER BY created_at", (conversation_id,)
            ).fetchall(),
        )
        guesses = {
            row["message_id"]: row["label"]
            for row in conn.execute(
                "SELECT message_id, label FROM feedback WHERE source = 'ai' AND message_id = ANY(%s)",
                ([m["id"] for m in messages],),
            )
        }
    if not messages:
        raise HTTPException(404, "Conversation not found.")
    return [{**m, "ai_feeling": guesses.get(m["id"])} for m in messages]


@staff_router.get("/health")
def health(pool: Pool, days: Days = 7) -> dict[str, Any]:
    at = {"days": days}
    with pool.connection() as conn:
        calls = conn.execute(
            f"""SELECT stage, count(*)::int AS calls,
                       (count(*) FILTER (WHERE status = 'error'))::int AS errors
                FROM spans WHERE environment <> 'eval' AND {SINCE}
                GROUP BY stage ORDER BY errors DESC, stage""",
            at,
        ).fetchall()
        # Only the work a person waited for. Labels are added after the reply is shown.
        times = conn.execute(
            f"""SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY ms) AS median_ms,
                       percentile_cont(0.95) WITHIN GROUP (ORDER BY ms) AS p95_ms
                FROM (SELECT sum(s.latency_ms)::float8 AS ms
                      FROM (SELECT reply_to FROM messages WHERE role = 'assistant' AND {SINCE}) r
                      JOIN spans s ON s.trace_id = r.reply_to AND s.stage <> 'turn_analysis'
                      GROUP BY s.trace_id) t""",
            at,
        ).fetchone()
        replies = conn.execute(
            f"""SELECT outcome, verification, count(*)::int AS count FROM messages
                WHERE role = 'assistant' AND {SINCE} GROUP BY 1, 2 ORDER BY 3 DESC""",
            at,
        ).fetchall()
        tasks = conn.execute(
            "SELECT status, count(*)::int AS count FROM tasks GROUP BY status"
        ).fetchall()
        evals = conn.execute(
            """SELECT id, variant, smoke, started_at, summary FROM eval_runs
               WHERE summary IS NOT NULL ORDER BY id DESC LIMIT 5"""
        ).fetchall()
    return {
        "calls": calls,
        **times,
        "replies": replies,
        "tasks": {row["status"]: row["count"] for row in tasks},
        "evals": evals,
    }


@staff_router.get("/review")
def review_queue(pool: Pool) -> list[dict[str, Any]]:
    with pool.connection() as conn:
        return open_items(conn)


class Decision(BaseModel):
    cause: Literal[
        "missing_fact", "wrong_answer", "bad_job_match", "outage_or_slow", "not_a_problem"
    ]
    note: Annotated[str, Field(max_length=500)] = ""


@staff_router.post("/review/{message_id}")
def close_item(message_id: UUID, body: Decision, pool: Pool) -> dict[str, bool]:
    with pool.connection() as conn:
        saved = conn.execute(
            """INSERT INTO review_decisions (message_id, cause, note)
               SELECT id, %s, %s FROM messages WHERE id = %s AND role = 'assistant'
               ON CONFLICT (message_id) DO UPDATE
               SET cause = excluded.cause, note = excluded.note, closed_at = now()
               RETURNING message_id""",
            (body.cause, body.note.strip(), message_id),
        ).fetchone()
    if not saved:
        raise HTTPException(404, "Reply not found.")
    return {"closed": True}


router = APIRouter()
router.include_router(sign_in_router)
router.include_router(staff_router)
