"""Runs queued tasks in one background thread inside the API.

It never polls, so Neon can sleep: it wakes when a task is added, or when a retry is due.
"""

import logging
import threading
from uuid import UUID

from fastapi import FastAPI
from psycopg import Connection
from psycopg_pool import ConnectionPool

from app.config import Settings, get_settings
from app.feedback.labels import label_turn
from app.llm.gateway import DailyCapReached, Gateway

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RETRY_AFTER_S = 60
CAP_RETRY_AFTER_S = 6 * 60 * 60
PAUSE_S = 2.0  # so a backlog doesn't use up the per-minute quota that live chats need

# A running task this old was left behind by a crash. Longer than a trace's 90 second limit.
DUE_AT = "CASE status WHEN 'queued' THEN run_after ELSE updated_at + interval '5 minutes' END"

_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None


def start(app: FastAPI) -> None:
    """Called once at startup: start the worker thread and sweep up tasks left from last time."""
    global _thread
    _stop.clear()
    _wake.set()
    _thread = threading.Thread(
        target=_loop, args=(app.state.pool, app.state.gateway), name="worker", daemon=True
    )
    _thread.start()


def wake() -> None:
    """Called after a task is added. Must return at once."""
    _wake.set()


def stop() -> None:
    """Called at shutdown."""
    _stop.set()
    _wake.set()
    if _thread:
        _thread.join(timeout=5)


def _loop(pool: ConnectionPool, gateway: Gateway) -> None:
    wait_s: float | None = None
    while not _stop.is_set():
        _wake.wait(wait_s)
        _wake.clear()
        try:
            while not _stop.is_set() and run_one(pool, gateway, get_settings()):
                _stop.wait(PAUSE_S)
            wait_s = _seconds_to_next(pool)
        except Exception as error:  # noqa: BLE001 - the worker must survive, for example, a database restart
            log.error("Worker stopped early: %s", type(error).__name__)
            wait_s = RETRY_AFTER_S


def run_one(pool: ConnectionPool, gateway: Gateway, settings: Settings) -> bool:
    """Run one due task. Returns False when there was nothing to do."""
    with pool.connection() as conn:
        task = conn.execute(
            f"""UPDATE tasks SET status = 'running', attempts = attempts + 1, updated_at = now()
                WHERE id = (
                    SELECT id FROM tasks
                    WHERE status IN ('queued', 'running') AND {DUE_AT} <= now()
                    ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED
                ) RETURNING id, kind, payload, attempts"""
        ).fetchone()
    if not task:
        return False
    try:
        if task["kind"] != "turn_analysis":
            raise ValueError("unknown kind of task")
        label_turn(pool, gateway, settings, UUID(task["payload"]["message_id"]))
    except DailyCapReached:
        with pool.connection() as conn:  # not the task's fault, so it doesn't use up an attempt
            _put_back(conn, task["id"], task["attempts"] - 1, CAP_RETRY_AFTER_S, "daily cap")
    except Exception as error:  # noqa: BLE001 - every failure is recorded on the task
        reason = type(error).__name__  # never the message, which could contain chat text
        log.warning("Task %s failed: %s", task["id"], reason)
        with pool.connection() as conn:
            if task["attempts"] < MAX_ATTEMPTS:
                delay = RETRY_AFTER_S * task["attempts"]
                _put_back(conn, task["id"], task["attempts"], delay, reason)
            else:
                conn.execute(
                    """UPDATE tasks SET status = 'failed', last_error = %s, updated_at = now()
                       WHERE id = %s""",
                    (reason, task["id"]),
                )
    else:
        with pool.connection() as conn:
            conn.execute(
                "UPDATE tasks SET status = 'done', last_error = NULL, updated_at = now() WHERE id = %s",
                (task["id"],),
            )
    return True


def _put_back(conn: Connection, task_id: int, attempts: int, delay_s: int, reason: str) -> None:
    conn.execute(
        """UPDATE tasks SET status = 'queued', attempts = %s, last_error = %s, updated_at = now(),
                  run_after = now() + make_interval(secs => %s)
           WHERE id = %s""",
        (attempts, reason, delay_s, task_id),
    )


def _seconds_to_next(pool: ConnectionPool) -> float | None:
    """How long until a retry is due, or None to sleep until a task is added."""
    with pool.connection() as conn:
        row = conn.execute(
            f"""SELECT extract(epoch FROM min({DUE_AT}) - now())::float8 AS seconds
                FROM tasks WHERE status IN ('queued', 'running')"""
        ).fetchone()
    return None if row["seconds"] is None else max(row["seconds"], 1.0)
