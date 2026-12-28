BEGIN;

CREATE TABLE IF NOT EXISTS call_history (
    linkedid          TEXT PRIMARY KEY,
    caller            TEXT,
    destination       TEXT,
    started_at        TIMESTAMPTZ NOT NULL,
    duration          VARCHAR(20) NOT NULL,
    duration_seconds  NUMERIC(12, 2) NOT NULL
                      CHECK (duration_seconds >= 0)
);

CREATE INDEX IF NOT EXISTS idx_call_history_started_at
    ON call_history (started_at DESC, linkedid DESC);

COMMIT;
