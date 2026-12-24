-- 0045_discord_oauth_state.sql (Slice 6; OD-F-5, EIR-06):
-- Single-use 10-min TTL state tokens for Discord OAuth2 identify linking,
-- plus short-lived pending confirmation tokens showing ASEC name and roll.

CREATE TABLE discord_oauth_state (
    state_hash       TEXT PRIMARY KEY,
    person_id        INTEGER NOT NULL REFERENCES person(id) ON DELETE RESTRICT,
    created_at       TEXT NOT NULL,
    expires_at       TEXT NOT NULL,
    consumed_at      TEXT NULL,
    pending_discord_id TEXT NULL,
    pending_confirm_hash TEXT NULL
);

CREATE INDEX idx_discord_oauth_state_person
    ON discord_oauth_state (person_id);
