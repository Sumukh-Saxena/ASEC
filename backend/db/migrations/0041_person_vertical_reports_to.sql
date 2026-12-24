-- 0041_person_vertical_reports_to.sql:
-- Move reports_to from person to person_vertical and add created_at (OD-F-1, FR-ROS-06).
-- Enforce:
--   * One role per person across all verticals.
--   * Only AH and Volunteer may hold multiple verticals.
--   * A manager edge requires the right role (Volunteer -> AH, AH -> Head)
--     AND membership in that same vertical.
--   * Recreate durable person_role_insert_guard (+ update guard) dropped by rebuild.

PRAGMA defer_foreign_keys = ON;

-- 1. Build person_vertical_new with reports_to and created_at while person.reports_to exists.
CREATE TABLE person_vertical_new (
    person_id   INTEGER NOT NULL REFERENCES person(id) ON DELETE RESTRICT,
    vertical_id INTEGER NOT NULL REFERENCES vertical(id) ON DELETE RESTRICT,
    reports_to  INTEGER NULL REFERENCES person(id) ON DELETE RESTRICT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (person_id, vertical_id),
    CHECK (reports_to IS NULL OR reports_to != person_id),
    CHECK (length(trim(created_at)) > 0)
);

INSERT INTO person_vertical_new (person_id, vertical_id, reports_to)
SELECT
    pv.person_id,
    pv.vertical_id,
    CASE
        WHEN p.reports_to IS NOT NULL
             AND p.reports_to != pv.person_id
             AND p.role IN ('Volunteer', 'AH')
             AND EXISTS (
                 SELECT 1
                 FROM person AS m
                 JOIN person_vertical AS mpv ON mpv.person_id = m.id
                 WHERE m.id = p.reports_to
                   AND mpv.vertical_id = pv.vertical_id
                   AND (
                       (p.role = 'Volunteer' AND m.role = 'AH')
                       OR (p.role = 'AH' AND m.role = 'Head')
                   )
             )
        THEN p.reports_to
        ELSE NULL
    END
FROM person_vertical AS pv
JOIN person AS p ON p.id = pv.person_id;

-- 2. Rebuild person without reports_to.
CREATE TABLE person_new (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    discord_user_id TEXT NULL,
    phone TEXT NOT NULL,
    role TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    roll_number TEXT NOT NULL,
    CHECK (length(trim(name)) > 0),
    CHECK (role IN ('Admin', 'Head', 'AH', 'Volunteer', 'FC', 'FCO')),
    CHECK (discord_user_id IS NULL OR length(trim(discord_user_id)) > 0),
    CHECK (length(trim(phone)) > 0),
    CHECK (length(trim(roll_number)) > 0),
    CHECK (active IN (0, 1)),
    UNIQUE (discord_user_id),
    UNIQUE (phone),
    UNIQUE (roll_number)
);

INSERT INTO person_new (id, name, discord_user_id, phone, role, active, roll_number)
SELECT id, name, discord_user_id, phone, role, active, roll_number
FROM person;

-- 3. Swap tables.
DROP TABLE person_vertical;
ALTER TABLE person_vertical_new RENAME TO person_vertical;

DROP TABLE person;
ALTER TABLE person_new RENAME TO person;

CREATE UNIQUE INDEX person_roll_number_nocase
    ON person (roll_number COLLATE NOCASE);

CREATE INDEX ix_person_vertical_reports_to
    ON person_vertical (vertical_id, reports_to);

-- 4. Recreate durable guards on person.
CREATE TRIGGER person_role_insert_guard
BEFORE INSERT ON person
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN NEW.role NOT IN ('Admin', 'Head', 'AH', 'Volunteer', 'FC', 'FCO')
            THEN RAISE(ABORT, 'person_role_known')
    END;
END;

CREATE TRIGGER person_role_update_guard
BEFORE UPDATE OF role ON person
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN NEW.role NOT IN ('Admin', 'Head', 'AH', 'Volunteer', 'FC', 'FCO')
            THEN RAISE(ABORT, 'person_role_known')
        WHEN NEW.role IN ('FC', 'FCO')
             AND EXISTS (
                 SELECT 1 FROM person_vertical WHERE person_id = NEW.id
             )
            THEN RAISE(ABORT, 'person_role_cannot_hold_vertical')
        WHEN NEW.role NOT IN ('AH', 'Volunteer')
             AND (SELECT COUNT(*) FROM person_vertical WHERE person_id = NEW.id) > 1
            THEN RAISE(ABORT, 'person_role_single_vertical_only')
        WHEN NEW.role != OLD.role
             AND EXISTS (
                 SELECT 1 FROM person_vertical
                 WHERE person_id = NEW.id AND reports_to IS NOT NULL
             )
            THEN RAISE(ABORT, 'person_role_change_breaks_reports_to')
        WHEN NEW.role != OLD.role
             AND EXISTS (
                 SELECT 1 FROM person_vertical
                 WHERE reports_to = NEW.id
             )
            THEN RAISE(ABORT, 'person_role_change_breaks_subordinates')
    END;
END;

-- 5. Durable guards on person_vertical.
CREATE TRIGGER person_vertical_insert_guard
BEFORE INSERT ON person_vertical
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN (SELECT role FROM person WHERE id = NEW.person_id) IN ('FC', 'FCO')
            THEN RAISE(ABORT, 'person_vertical_role_forbidden')
        WHEN (SELECT role FROM person WHERE id = NEW.person_id) NOT IN ('AH', 'Volunteer')
             AND EXISTS (
                 SELECT 1 FROM person_vertical
                 WHERE person_id = NEW.person_id
                   AND vertical_id != NEW.vertical_id
             )
            THEN RAISE(ABORT, 'person_vertical_multi_vertical_forbidden')
        WHEN NEW.reports_to = NEW.person_id
            THEN RAISE(ABORT, 'person_vertical_cannot_report_to_self')
        WHEN NEW.reports_to IS NOT NULL
             AND (SELECT role FROM person WHERE id = NEW.person_id) NOT IN ('Volunteer', 'AH')
            THEN RAISE(ABORT, 'person_vertical_role_cannot_have_manager')
        WHEN NEW.reports_to IS NOT NULL
             AND NOT EXISTS (
                 SELECT 1 FROM person_vertical AS mpv
                 WHERE mpv.person_id = NEW.reports_to
                   AND mpv.vertical_id = NEW.vertical_id
             )
            THEN RAISE(ABORT, 'person_vertical_manager_not_in_vertical')
        WHEN NEW.reports_to IS NOT NULL
             AND (SELECT role FROM person WHERE id = NEW.person_id) = 'Volunteer'
             AND (SELECT role FROM person WHERE id = NEW.reports_to) != 'AH'
            THEN RAISE(ABORT, 'person_vertical_volunteer_manager_must_be_ah')
        WHEN NEW.reports_to IS NOT NULL
             AND (SELECT role FROM person WHERE id = NEW.person_id) = 'AH'
             AND (SELECT role FROM person WHERE id = NEW.reports_to) != 'Head'
            THEN RAISE(ABORT, 'person_vertical_ah_manager_must_be_head')
    END;
END;

CREATE TRIGGER person_vertical_update_guard
BEFORE UPDATE ON person_vertical
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN (SELECT role FROM person WHERE id = NEW.person_id) IN ('FC', 'FCO')
            THEN RAISE(ABORT, 'person_vertical_role_forbidden')
        WHEN NEW.person_id != OLD.person_id
             AND (SELECT role FROM person WHERE id = NEW.person_id) NOT IN ('AH', 'Volunteer')
             AND EXISTS (
                 SELECT 1 FROM person_vertical
                 WHERE person_id = NEW.person_id
                   AND NOT (person_id = OLD.person_id AND vertical_id = OLD.vertical_id)
             )
            THEN RAISE(ABORT, 'person_vertical_multi_vertical_forbidden')
        WHEN NEW.reports_to = NEW.person_id
            THEN RAISE(ABORT, 'person_vertical_cannot_report_to_self')
        WHEN NEW.reports_to IS NOT NULL
             AND (SELECT role FROM person WHERE id = NEW.person_id) NOT IN ('Volunteer', 'AH')
            THEN RAISE(ABORT, 'person_vertical_role_cannot_have_manager')
        WHEN NEW.reports_to IS NOT NULL
             AND NOT EXISTS (
                 SELECT 1 FROM person_vertical AS mpv
                 WHERE mpv.person_id = NEW.reports_to
                   AND mpv.vertical_id = NEW.vertical_id
             )
            THEN RAISE(ABORT, 'person_vertical_manager_not_in_vertical')
        WHEN NEW.reports_to IS NOT NULL
             AND (SELECT role FROM person WHERE id = NEW.person_id) = 'Volunteer'
             AND (SELECT role FROM person WHERE id = NEW.reports_to) != 'AH'
            THEN RAISE(ABORT, 'person_vertical_volunteer_manager_must_be_ah')
        WHEN NEW.reports_to IS NOT NULL
             AND (SELECT role FROM person WHERE id = NEW.person_id) = 'AH'
             AND (SELECT role FROM person WHERE id = NEW.reports_to) != 'Head'
            THEN RAISE(ABORT, 'person_vertical_ah_manager_must_be_head')
    END;
END;

CREATE TRIGGER person_vertical_delete_guard
BEFORE DELETE ON person_vertical
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN EXISTS (
            SELECT 1 FROM person_vertical
            WHERE vertical_id = OLD.vertical_id
              AND reports_to = OLD.person_id
        )
            THEN RAISE(ABORT, 'person_vertical_has_subordinates')
    END;
END;
