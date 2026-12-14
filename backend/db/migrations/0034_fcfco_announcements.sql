-- 0034: direct FC/FCO announcements, vertical audience snapshot and feed.
-- Existing proposal accepted announcements retain their IDs and relationships.
PRAGMA defer_foreign_keys = ON;

CREATE TABLE announcement_new (
    id INTEGER PRIMARY KEY,
    proposal_id INTEGER,
    accepted_by INTEGER NOT NULL,
    accepted_at TEXT NOT NULL,
    audience_type TEXT NOT NULL,
    audience_vertical_id INTEGER,
    audience_ah_person_id INTEGER,
    content TEXT,
    CHECK (audience_type IN ('VERTICAL', 'AH_VOLUNTEERS', 'FCFCO')),
    CHECK (audience_type = 'FCFCO' OR audience_vertical_id IS NOT NULL),
    CHECK (audience_type != 'AH_VOLUNTEERS' OR audience_ah_person_id IS NOT NULL),
    CHECK (audience_type != 'FCFCO' OR (proposal_id IS NULL AND length(trim(content)) > 0)),
    CHECK (audience_type = 'FCFCO' OR proposal_id IS NOT NULL),
    CHECK (length(trim(accepted_at)) > 0),
    UNIQUE (proposal_id),
    FOREIGN KEY (proposal_id) REFERENCES proposal (id) ON DELETE RESTRICT,
    FOREIGN KEY (accepted_by) REFERENCES person (id) ON DELETE RESTRICT,
    FOREIGN KEY (audience_vertical_id) REFERENCES vertical (id) ON DELETE RESTRICT,
    FOREIGN KEY (audience_ah_person_id) REFERENCES person (id) ON DELETE RESTRICT
);

CREATE TRIGGER announcement_new_guards
BEFORE INSERT ON announcement_new
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN NEW.audience_type NOT IN ('VERTICAL', 'AH_VOLUNTEERS', 'FCFCO')
            THEN RAISE(ABORT, 'announcement_audience_type_known')
        WHEN NEW.audience_type != 'FCFCO' AND NEW.audience_vertical_id IS NULL
            THEN RAISE(ABORT, 'announcement_audience_vertical_required')
        WHEN NEW.audience_type = 'AH_VOLUNTEERS' AND NEW.audience_ah_person_id IS NULL
            THEN RAISE(ABORT, 'announcement_ah_sender_required')
        WHEN NEW.audience_type = 'FCFCO' AND (NEW.proposal_id IS NOT NULL
             OR NEW.content IS NULL OR length(trim(NEW.content)) = 0)
            THEN RAISE(ABORT, 'festival_announcement_content_required')
    END;
END;

INSERT INTO announcement_new
    (id, proposal_id, accepted_by, accepted_at, audience_type,
     audience_vertical_id, audience_ah_person_id, content)
SELECT a.id, a.proposal_id, a.accepted_by, a.accepted_at, a.audience_type,
       a.audience_vertical_id, a.audience_ah_person_id, NULL
FROM announcement AS a;

DROP TRIGGER announcement_new_guards;
DROP TABLE announcement;
ALTER TABLE announcement_new RENAME TO announcement;

CREATE TABLE announcement_audience_vertical (
    announcement_id INTEGER NOT NULL REFERENCES announcement (id) ON DELETE RESTRICT,
    vertical_id INTEGER NOT NULL REFERENCES vertical (id) ON DELETE RESTRICT,
    PRIMARY KEY (announcement_id, vertical_id)
);
CREATE INDEX announcement_audience_vertical_lookup
    ON announcement_audience_vertical (vertical_id, announcement_id);

CREATE TRIGGER announcement_guards
BEFORE INSERT ON announcement
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN NEW.audience_type NOT IN ('VERTICAL', 'AH_VOLUNTEERS', 'FCFCO')
            THEN RAISE(ABORT, 'announcement_audience_type_known')
        WHEN NEW.audience_type != 'FCFCO' AND NEW.audience_vertical_id IS NULL
            THEN RAISE(ABORT, 'announcement_audience_vertical_required')
        WHEN NEW.audience_type = 'AH_VOLUNTEERS' AND NEW.audience_ah_person_id IS NULL
            THEN RAISE(ABORT, 'announcement_ah_sender_required')
        WHEN NEW.audience_type = 'FCFCO' AND (NEW.proposal_id IS NOT NULL
             OR NEW.content IS NULL OR length(trim(NEW.content)) = 0)
            THEN RAISE(ABORT, 'festival_announcement_content_required')
    END;
END;
