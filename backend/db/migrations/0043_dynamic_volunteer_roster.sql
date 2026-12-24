-- 0043_dynamic_volunteer_roster.sql (Slice 3; OD-F-3, FR-ROS-04/05):
-- Make person.phone nullable (collected during volunteer onboarding) and
-- enforce phone uniqueness among ACTIVE people only.
-- Preserves google_uid, google_display_name, and all role guards.

CREATE TABLE person_new (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    discord_user_id TEXT NULL,
    phone TEXT NULL,
    role TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    roll_number TEXT NOT NULL,
    google_uid TEXT NULL,
    google_display_name TEXT NULL,
    CHECK (length(trim(name)) > 0),
    CHECK (role IN ('Admin', 'Head', 'AH', 'Volunteer', 'FC', 'FCO')),
    CHECK (discord_user_id IS NULL OR length(trim(discord_user_id)) > 0),
    CHECK (phone IS NULL OR length(trim(phone)) > 0),
    CHECK (length(trim(roll_number)) > 0),
    CHECK (active IN (0, 1)),
    UNIQUE (discord_user_id),
    UNIQUE (roll_number)
);

INSERT INTO person_new (
    id, name, discord_user_id, phone, role, active, roll_number,
    google_uid, google_display_name
)
SELECT
    id, name, discord_user_id, phone, role, active, roll_number,
    google_uid, google_display_name
FROM person;

DROP TRIGGER IF EXISTS person_vertical_insert_guard;
DROP TRIGGER IF EXISTS person_vertical_update_guard;

DROP TABLE person;
ALTER TABLE person_new RENAME TO person;

CREATE UNIQUE INDEX person_roll_number_nocase
    ON person (roll_number COLLATE NOCASE);

CREATE UNIQUE INDEX idx_person_active_phone_unique
    ON person (phone)
    WHERE active = 1 AND phone IS NOT NULL;

CREATE UNIQUE INDEX idx_person_google_uid_unique
    ON person (google_uid)
    WHERE google_uid IS NOT NULL;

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
