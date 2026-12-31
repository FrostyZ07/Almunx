import hashlib
import json

from psycopg import Connection

from app.agent.kb import KnowledgeBase
from app.agent.prompt import RULES
from app.agent.retrieval import CHUNKS, MORE_CHUNKS
from app.agent.types import Tool
from app.agent.verifier import INSTRUCTIONS
from app.config import Settings


def current_release(
    conn: Connection, settings: Settings, kb: KnowledgeBase, tools: list[Tool]
) -> int:
    """The number of this exact combination, created the first time it is seen.

    Deploying an older version again gives its old number back, so a rollback is easy to see.
    """
    models = {
        role: getattr(settings, f"model_{role}")
        for role in ("agent", "verify", "label", "rank", "embed")
    }
    prompt = json.dumps(
        [RULES, INSTRUCTIONS, [[t.name, t.description, t.parameters] for t in tools]]
    )
    prompt_version = hashlib.sha256(prompt.encode()).hexdigest()[:8]
    fingerprint = json.dumps(
        [prompt_version, kb.hash, models, [CHUNKS, MORE_CHUNKS, settings.verify_replies]],
        sort_keys=True,
    )
    conn.execute(
        """INSERT INTO releases (fingerprint, prompt_version, kb_hash, models)
           VALUES (%s, %s, %s, %s) ON CONFLICT (fingerprint) DO NOTHING""",
        (fingerprint, prompt_version, kb.hash, json.dumps(models)),
    )
    row = conn.execute("SELECT id FROM releases WHERE fingerprint = %s", (fingerprint,)).fetchone()
    return row["id"]
