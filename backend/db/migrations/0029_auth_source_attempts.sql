-- 0029_auth_source_attempts.sql: bounded, short-lived source rate-limit evidence.
-- Only a keyed HMAC is persisted; raw client addresses never enter the database.
CREATE TABLE auth_source_attempt (
    id           INTEGER PRIMARY KEY,
    address_hash TEXT NOT NULL,
    kind         TEXT NOT NULL,
    attempted_at TEXT NOT NULL,
    CHECK (length(address_hash) = 64),
    CHECK (address_hash NOT GLOB '*[^0-9a-f]*'),
    CHECK (kind IN ('OTP_REQUEST', 'VERIFY')),
    CHECK (length(trim(attempted_at)) > 0)
);

CREATE INDEX ix_auth_source_attempt_window
    ON auth_source_attempt (attempted_at);
CREATE INDEX ix_auth_source_attempt_address
    ON auth_source_attempt (address_hash, kind, attempted_at);
