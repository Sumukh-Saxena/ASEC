-- 0046_discord_interactions.sql (Slice 8; OD-F-6, EIR-06):
-- Idempotency table for Discord /task slash command interactions.

CREATE TABLE discord_interaction (
    interaction_id TEXT PRIMARY KEY,
    response_json  TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
