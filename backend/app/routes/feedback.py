from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.feedback.labels import Feeling
from app.session import OptionalUser, Pool

router = APIRouter(prefix="/api")


class Rating(BaseModel):
    label: Feeling | None  # null takes the rating back


@router.put("/feedback/{message_id}")
def rate_reply(message_id: UUID, body: Rating, user_id: OptionalUser, pool: Pool) -> dict[str, Any]:
    """Save how a person felt about a reply in their own chat."""
    with pool.connection() as conn:
        reply = conn.execute(
            """SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id
               WHERE m.id = %s AND m.role = 'assistant' AND c.user_id = %s""",
            (message_id, user_id),
        ).fetchone()
        if not reply:
            raise HTTPException(404, "Reply not found.")
        if body.label is None:
            conn.execute(
                "DELETE FROM feedback WHERE message_id = %s AND source = 'human'", (message_id,)
            )
        else:
            conn.execute(
                """INSERT INTO feedback (message_id, source, label) VALUES (%s, 'human', %s)
                   ON CONFLICT (message_id, source)
                   DO UPDATE SET label = excluded.label, updated_at = now()""",
                (message_id, body.label),
            )
    return {"label": body.label}
