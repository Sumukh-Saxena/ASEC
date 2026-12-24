-- 0048_person_correction_clear.sql (OD-F-5):
-- Allow roster-correct --clear to record '[NO_DISCORD_ID]' as the new masked value.

CREATE TABLE person_correction_new (
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    old_discord_user_id_masked TEXT NOT NULL,
    old_discord_user_id_hash TEXT NOT NULL,
    new_discord_user_id_masked TEXT NOT NULL,
    new_discord_user_id_hash TEXT NOT NULL,
    reason TEXT NOT NULL,
    corrected_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    override_flag TEXT,
    CHECK (old_discord_user_id_masked IN ('[DISCORD_ID]', '[NO_DISCORD_ID]')),
    CHECK (new_discord_user_id_masked IN ('[DISCORD_ID]', '[NO_DISCORD_ID]')),
    CHECK (length(old_discord_user_id_hash) = 64),
    CHECK (old_discord_user_id_hash NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(new_discord_user_id_hash) = 64),
    CHECK (new_discord_user_id_hash NOT GLOB '*[^0-9a-f]*'),
    CHECK (length(trim(reason)) > 0),
    CHECK (length(trim(corrected_at)) > 0),
    CHECK (length(trim(actor)) > 0),
    CHECK (override_flag IS NULL
        OR override_flag = '--allow-rounded-discord-id')
);

INSERT INTO person_correction_new (
    id, person_id, old_discord_user_id_masked, old_discord_user_id_hash,
    new_discord_user_id_masked, new_discord_user_id_hash, reason,
    corrected_at, actor, override_flag
)
SELECT
    id, person_id, old_discord_user_id_masked, old_discord_user_id_hash,
    new_discord_user_id_masked, new_discord_user_id_hash, reason,
    corrected_at, actor, override_flag
FROM person_correction;

DROP TABLE person_correction;
ALTER TABLE person_correction_new RENAME TO person_correction;

CREATE INDEX ix_person_correction_person_time
    ON person_correction (person_id, corrected_at, id);

CREATE TRIGGER person_correction_no_update
BEFORE UPDATE ON person_correction
FOR EACH ROW BEGIN
    SELECT RAISE(ABORT, 'person_correction_append_only');
END;

CREATE TRIGGER person_correction_no_delete
BEFORE DELETE ON person_correction
FOR EACH ROW BEGIN
    SELECT RAISE(ABORT, 'person_correction_append_only');
END;
