-- Vectors for Knowledge Base chunks. The text itself stays in Git.
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

-- Keyed by content, so an edit re-embeds only the chunks that changed and a rollback costs nothing.
CREATE TABLE kb_embeddings (
    chunk_hash  text NOT NULL,
    model       text NOT NULL,
    embedding   public.vector(768) NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (chunk_hash, model)
);

-- Read from Google's pricing page on 31 December 2026. Embeddings have no output or cached price.
INSERT INTO model_prices VALUES
    ('gemini-3.1-flash-lite', '2026-01-01Z', 0.25, 0.025, 1.50),
    ('gemini-embedding-2',    '2026-01-01Z', 0.20, 0.20,  0);
