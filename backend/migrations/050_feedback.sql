-- How a person felt about a reply. The human's own rating and the AI's guess are separate rows,
-- so one can never overwrite the other.
CREATE TABLE feedback (
    message_id  uuid NOT NULL REFERENCES messages ON DELETE CASCADE,  -- the assistant's reply
    source      text NOT NULL CHECK (source IN ('human', 'ai')),
    label       text NOT NULL CHECK (label IN ('happy', 'neutral', 'unhappy')),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (message_id, source)
);

CREATE TABLE question_labels (
    message_id     uuid PRIMARY KEY REFERENCES messages ON DELETE CASCADE,  -- the user's message
    question_type  text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- Only decisions are stored. Open items are worked out from feedback and outcomes.
CREATE TABLE review_decisions (
    message_id  uuid PRIMARY KEY REFERENCES messages ON DELETE CASCADE,  -- the assistant's reply
    cause       text NOT NULL CHECK (cause IN ('missing_fact', 'wrong_answer', 'bad_job_match',
                                               'outage_or_slow', 'not_a_problem')),
    note        text NOT NULL DEFAULT '',
    closed_at   timestamptz NOT NULL DEFAULT now()
);
