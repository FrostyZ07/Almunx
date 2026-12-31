-- One row per numbered combination of prompt, Knowledge Base, models and settings.
CREATE TABLE releases (
    id              int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fingerprint     text NOT NULL UNIQUE,
    prompt_version  text NOT NULL,
    kb_hash         text NOT NULL,
    models          jsonb NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    token_hash   text NOT NULL UNIQUE,   -- the cookie itself is never stored
    profile      jsonb,                  -- Batch 3
    preferences  jsonb,                  -- Batch 3
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE conversations (
    id          uuid PRIMARY KEY,        -- made by the client, so a retry can't create a second chat
    user_id     uuid NOT NULL REFERENCES users ON DELETE CASCADE,
    channel     text NOT NULL DEFAULT 'web',
    title       text NOT NULL,
    busy_until  timestamptz,             -- lease: one turn at a time, and it expires after a crash
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX conversations_by_user ON conversations (user_id, updated_at DESC);

-- A user message's id is also the trace_id of every call made to answer it.
CREATE TABLE messages (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id    uuid NOT NULL REFERENCES conversations ON DELETE CASCADE,
    role               text NOT NULL CHECK (role IN ('user', 'assistant')),
    text               text NOT NULL,
    client_message_id  uuid,             -- user messages only
    reply_to           uuid UNIQUE REFERENCES messages ON DELETE CASCADE,  -- replies only: one each
    outcome            text CHECK (outcome IN ('answered', 'not_in_kb', 'safe_reply')),
    verification       text CHECK (verification IN ('verified', 'unverified', 'skipped', 'failed')),
    sections           text[] NOT NULL DEFAULT '{}',
    cards              jsonb NOT NULL DEFAULT '[]',
    release_id         int REFERENCES releases,
    created_at         timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (conversation_id, client_message_id),
    CHECK ((role = 'user') = (client_message_id IS NOT NULL)),
    CHECK ((role = 'assistant') = (reply_to IS NOT NULL))
);
CREATE INDEX messages_in_order ON messages (conversation_id, created_at);

-- One row per attempt at a model or tool call. Never put resume text or links in here.
CREATE TABLE spans (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trace_id           uuid NOT NULL,
    conversation_id    uuid REFERENCES conversations ON DELETE SET NULL,
    release_id         int REFERENCES releases,
    environment        text NOT NULL,
    stage              text NOT NULL,
    model              text,             -- null for tool calls
    attempt            int NOT NULL DEFAULT 1,
    input_tokens       int NOT NULL DEFAULT 0,  -- includes cached_tokens
    cached_tokens      int NOT NULL DEFAULT 0,
    output_tokens      int NOT NULL DEFAULT 0,  -- excludes thinking_tokens
    thinking_tokens    int NOT NULL DEFAULT 0,
    cost_usd           numeric(12, 8) NOT NULL DEFAULT 0,
    latency_ms         int NOT NULL,
    status             text NOT NULL CHECK (status IN ('ok', 'error')),
    error              text,
    created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX spans_by_trace ON spans (trace_id);
CREATE INDEX spans_by_conversation ON spans (conversation_id);
CREATE INDEX spans_by_time ON spans (created_at);

-- USD per 1M tokens on the paid tier. Thinking tokens are billed as output.
CREATE TABLE model_prices (
    model           text NOT NULL,
    effective_from  timestamptz NOT NULL,
    input_usd       numeric(10, 4) NOT NULL,
    cached_usd      numeric(10, 4) NOT NULL,
    output_usd      numeric(10, 4) NOT NULL,
    PRIMARY KEY (model, effective_from)
);
INSERT INTO model_prices VALUES
    ('gemini-3.5-flash-lite', '2026-01-01Z', 0.30, 0.03, 2.50),
    ('gemini-3.8-flash',      '2026-01-01Z', 0.75, 0.075, 3.75),
    ('gemini-3.8-flash',      '2027-01-01Z', 1.50, 0.15, 7.50);
