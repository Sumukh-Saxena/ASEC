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
