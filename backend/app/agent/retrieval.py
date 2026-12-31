"""Finds the Knowledge Base chunks closest in meaning to a question."""

from uuid import uuid4

from app.agent.kb import Chunk, KnowledgeBase
from app.config import Settings
from app.llm.gateway import Gateway, Trace

CHUNKS = 5
MORE_CHUNKS = 10  # used once, when the answer isn't in the first five


def search_text(history: list[dict]) -> str:
    """The new question with the one before it, so "and the other plan?" finds something."""
    questions = [message["text"] for message in history if message["role"] == "user"]
    return "\n".join(questions[-2:])


def search(
    gateway: Gateway, trace: Trace, settings: Settings, kb: KnowledgeBase, text: str
) -> list[Chunk]:
    """The closest chunks, best first. Raises ModelUnavailable if Gemini can't be used."""
    model = settings.model_embed
    _embed_missing(gateway, trace.environment, model, kb)
    [vector] = gateway.embed(
        trace, "retrieve", model=model, texts=[f"task: question answering | query: {text}"]
    )
    by_hash = {chunk.hash: chunk for chunk in kb.chunks}
    with gateway.pool.connection() as conn:
        rows = conn.execute(
            """SELECT chunk_hash FROM kb_embeddings
               WHERE model = %s AND chunk_hash = ANY(%s)
               ORDER BY embedding OPERATOR(public.<=>) %s::public.vector LIMIT %s""",
            (model, list(by_hash), _literal(vector), MORE_CHUNKS),
        ).fetchall()
    return [by_hash[row["chunk_hash"]] for row in rows]


def _embed_missing(gateway: Gateway, environment: str, model: str, kb: KnowledgeBase) -> None:
    """Embed chunks that have no vector yet. Normally only the first question after a KB change."""
    with gateway.pool.connection() as conn:
        rows = conn.execute(
            "SELECT chunk_hash FROM kb_embeddings WHERE model = %s AND chunk_hash = ANY(%s)",
            (model, [chunk.hash for chunk in kb.chunks]),
        ).fetchall()
    known = {row["chunk_hash"] for row in rows}
    missing = [chunk for chunk in kb.chunks if chunk.hash not in known]
    if not missing:
        return
    # Its own trace: one person's question shouldn't carry the cost of preparing the whole KB.
    trace = Trace(trace_id=uuid4(), environment=environment)
    vectors = gateway.embed(
        trace, "kb_index", model=model, texts=[chunk.document for chunk in missing]
    )
    with gateway.pool.connection() as conn, conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO kb_embeddings (chunk_hash, model, embedding)
               VALUES (%s, %s, %s::public.vector) ON CONFLICT DO NOTHING""",
            [(c.hash, model, _literal(v)) for c, v in zip(missing, vectors, strict=True)],
        )


def _literal(vector: list[float]) -> str:
    return "[" + ",".join(map(str, vector)) + "]"
