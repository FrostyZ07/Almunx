CREATE TABLE eval_runs (
    id serial PRIMARY KEY,
    variant text NOT NULL,          -- 'normal', or what was changed on purpose
    sets text[] NOT NULL,
    smoke boolean NOT NULL,
    release_id int REFERENCES releases (id),
    started_at timestamptz NOT NULL DEFAULT now(),
    summary jsonb                   -- filled in after each session, so a half-finished run shows too
);

CREATE TABLE eval_results (
    run_id int NOT NULL REFERENCES eval_runs (id) ON DELETE CASCADE,
    case_id text NOT NULL,
    attempt int NOT NULL,
    passed boolean NOT NULL,
    reason text NOT NULL,
    output jsonb NOT NULL,
    trace_id uuid NOT NULL,
    PRIMARY KEY (run_id, case_id, attempt)
);
