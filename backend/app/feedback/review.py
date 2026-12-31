"""The review queue: replies that a person at Alumnx should look at."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import Connection


@dataclass(frozen=True)
class ReviewItem:
    message_id: UUID  # the assistant's reply
    conversation_id: UUID
    question: str
    reply: str
    outcome: str  # answered, not_in_kb or safe_reply
    human: str | None  # the person's own rating
    ai: str | None  # the AI's guess
    question_type: str | None
    similar_gaps: int  # unanswered questions of the same type, this one included
    created_at: datetime


def urgency(item: ReviewItem) -> int:
    """Higher numbers are reviewed first. Items with the same number are shown newest first."""
    feeling = item.human or item.ai
    if item.outcome == "answered" and feeling == "unhappy":
        # We gave a confident answer and it went badly, so it may be wrong: the worst failure.
        return 400 if item.human else 300
    # Nobody was misled here. Facts that more people miss come first, and unhappy people before others.
    asked = min(item.similar_gaps, 99) if item.outcome == "not_in_kb" else 0
    return asked + (100 if feeling == "unhappy" else 0)


def open_items(conn: Connection, limit: int = 100) -> list[dict[str, Any]]:
    """Unhappy or unanswered replies that nobody has closed, or that got a new rating since.

    The AI's guess only counts when the person gave no rating.
    """
    rows = conn.execute(
        """WITH replies AS (
               SELECT r.id AS message_id, r.conversation_id, q.text AS question, r.text AS reply,
                      r.outcome, h.label AS human, a.label AS ai, l.question_type, r.created_at,
                      h.updated_at AS rated_at,
                      count(*) FILTER (WHERE r.outcome = 'not_in_kb')
                          OVER (PARTITION BY l.question_type)::int AS similar_gaps
               FROM messages r JOIN messages q ON q.id = r.reply_to
               LEFT JOIN feedback h ON h.message_id = r.id AND h.source = 'human'
               LEFT JOIN feedback a ON a.message_id = r.id AND a.source = 'ai'
               LEFT JOIN question_labels l ON l.message_id = q.id
           )
           SELECT replies.* FROM replies LEFT JOIN review_decisions d USING (message_id)
           WHERE (coalesce(human, ai) = 'unhappy' OR outcome IN ('not_in_kb', 'safe_reply'))
             AND (d.message_id IS NULL OR rated_at > d.closed_at)
           ORDER BY replies.created_at DESC"""
    ).fetchall()
    items = [ReviewItem(**{k: v for k, v in row.items() if k != "rated_at"}) for row in rows]
    # sorted() keeps the newest first among equals.
    return [vars(item) for item in sorted(items, key=urgency, reverse=True)[:limit]]
