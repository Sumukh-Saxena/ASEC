-- 0031_fcfco_roles.sql: permit FC/FCO roster roles without weakening integrity.

PRAGMA defer_foreign_keys = ON;

CREATE TABLE person_new (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    discord_user_id TEXT NULL,
    phone TEXT NOT NULL,
    role TEXT NOT NULL,
    reports_to INTEGER NULL REFERENCES person_new (id) ON DELETE RESTRICT,
    active INTEGER NOT NULL DEFAULT 1,
    roll_number TEXT NOT NULL,
    CHECK (length(trim(name)) > 0),
    CHECK (role IN ('Admin', 'Head', 'AH', 'Volunteer', 'FC', 'FCO')),
    CHECK (role NOT IN ('FC', 'FCO') OR reports_to IS NULL),
    CHECK (discord_user_id IS NULL OR length(trim(discord_user_id)) > 0),
    CHECK (length(trim(phone)) > 0),
    CHECK (length(trim(roll_number)) > 0),
    CHECK (active IN (0, 1)),
    UNIQUE (discord_user_id),
    UNIQUE (phone),
    UNIQUE (roll_number)
);

CREATE TRIGGER person_new_guards
BEFORE INSERT ON person_new
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN NEW.phone IS NULL OR length(trim(NEW.phone)) = 0
            THEN RAISE(ABORT, 'person_phone_required')
        WHEN NEW.roll_number IS NULL OR length(trim(NEW.roll_number)) = 0
            THEN RAISE(ABORT, 'person_roll_number_required')
        WHEN NEW.role NOT IN ('Admin', 'Head', 'AH', 'Volunteer', 'FC', 'FCO')
            THEN RAISE(ABORT, 'person_role_known')
        WHEN NEW.role IN ('FC', 'FCO') AND NEW.reports_to IS NOT NULL
            THEN RAISE(ABORT, 'person_role_cannot_have_manager')
        WHEN NEW.reports_to = NEW.id
            THEN RAISE(ABORT, 'person_cannot_report_to_self')
        WHEN NEW.reports_to IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM person_new p2 WHERE p2.id = NEW.reports_to)
            THEN RAISE(ABORT, 'person_reports_to_must_name_a_person')
    END;
END;

INSERT INTO person_new (id, name, discord_user_id, phone, role, reports_to, active, roll_number)
SELECT id, name, discord_user_id, phone, role, reports_to, active, roll_number
FROM person;

DROP TRIGGER person_new_guards;
DROP TABLE person;
ALTER TABLE person_new RENAME TO person;

-- 0016's insert guard lived on its temporary rebuild table and disappeared
-- after the migration. Keep an equivalent guard on the durable table.
CREATE TRIGGER person_role_insert_guard
BEFORE INSERT ON person
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN NEW.role NOT IN ('Admin', 'Head', 'AH', 'Volunteer', 'FC', 'FCO')
            THEN RAISE(ABORT, 'person_role_known')
        WHEN NEW.role IN ('FC', 'FCO') AND NEW.reports_to IS NOT NULL
            THEN RAISE(ABORT, 'person_role_cannot_have_manager')
    END;
END;
