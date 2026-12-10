-- 0028_consent_records.sql: append-only consent tied to the exact notice served.
-- The retention procedure (DR-07) must include this table when it is implemented.
CREATE TABLE consent_record (
    person_id INTEGER NOT NULL,
    notice_version TEXT NOT NULL,
    accepted_at TEXT NOT NULL,
    text_sha256 TEXT NOT NULL,
    PRIMARY KEY (person_id, notice_version),
    CHECK (length(trim(notice_version)) > 0),
    CHECK (length(trim(accepted_at)) > 0),
    CHECK (length(text_sha256) = 64),
    FOREIGN KEY (person_id) REFERENCES person (id) ON DELETE RESTRICT
);

CREATE INDEX ix_consent_record_person_time
    ON consent_record (person_id, accepted_at DESC);
