-- 0050_roster_admin_audit.sql:
-- Append-only audit log for CLI roster leader additions/replacements and
-- identity corrections (name, roll_number, phone). Raw PII is never stored;
-- only masked tokens and SHA-256 hashes are recorded.

CREATE TABLE roster_admin_audit (
    id INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    action TEXT NOT NULL,
    field_name TEXT,
    old_value_masked TEXT,
    old_value_hash TEXT,
    new_value_masked TEXT,
    new_value_hash TEXT,
    vertical_id INTEGER,
    reason TEXT NOT NULL,
    acted_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    CHECK (action IN (
        'ADD_LEADER',
        'REPLACE_LEADER',
        'CORRECT_NAME',
        'CORRECT_ROLL_NUMBER',
        'CORRECT_PHONE'
    )),
    CHECK (old_value_hash IS NULL
        OR (length(old_value_hash) = 64 AND old_value_hash NOT GLOB '*[^0-9a-f]*')),
    CHECK (new_value_hash IS NULL
        OR (length(new_value_hash) = 64 AND new_value_hash NOT GLOB '*[^0-9a-f]*')),
    CHECK (length(trim(reason)) > 0),
    CHECK (length(trim(acted_at)) > 0),
    CHECK (length(trim(actor)) > 0)
);

CREATE INDEX ix_roster_admin_audit_person_time
    ON roster_admin_audit (person_id, acted_at, id);

CREATE TRIGGER roster_admin_audit_no_update
BEFORE UPDATE ON roster_admin_audit
FOR EACH ROW BEGIN
    SELECT RAISE(ABORT, 'roster_admin_audit_append_only');
END;

CREATE TRIGGER roster_admin_audit_no_delete
BEFORE DELETE ON roster_admin_audit
FOR EACH ROW BEGIN
    SELECT RAISE(ABORT, 'roster_admin_audit_append_only');
END;
