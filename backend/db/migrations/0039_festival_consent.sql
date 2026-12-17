-- 0039_festival_consent.sql: scope consent_record to festival_id while
-- preserving existing acceptance timestamps, notice versions, and SHA-256 hashes.
CREATE TABLE consent_record_new (
    person_id INTEGER NOT NULL,
    festival_id TEXT NOT NULL DEFAULT 'default',
    notice_version TEXT NOT NULL,
    accepted_at TEXT NOT NULL,
    text_sha256 TEXT NOT NULL,
    PRIMARY KEY (person_id, festival_id, notice_version),
    CHECK (length(trim(festival_id)) > 0),
    CHECK (length(trim(notice_version)) > 0),
    CHECK (length(trim(accepted_at)) > 0),
    CHECK (length(text_sha256) = 64),
    FOREIGN KEY (person_id) REFERENCES person (id) ON DELETE RESTRICT
);

INSERT INTO consent_record_new (
    person_id,
    festival_id,
    notice_version,
    accepted_at,
    text_sha256
)
SELECT
    person_id,
    'default',
    notice_version,
    accepted_at,
    text_sha256
FROM consent_record;

DROP TABLE consent_record;
ALTER TABLE consent_record_new RENAME TO consent_record;

CREATE INDEX ix_consent_record_person_time
    ON consent_record (person_id, festival_id, accepted_at DESC);
