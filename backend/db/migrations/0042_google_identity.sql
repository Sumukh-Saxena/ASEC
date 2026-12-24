-- Slice 2 (OD-F-2, FR-ROS-03): Google sign-in identity columns on person.
-- Forward-only migration: existing rows keep NULL until first Google sign-in.

ALTER TABLE person ADD COLUMN google_uid TEXT;
ALTER TABLE person ADD COLUMN google_display_name TEXT;

CREATE UNIQUE INDEX idx_person_google_uid_unique
    ON person(google_uid)
    WHERE google_uid IS NOT NULL;
