-- 0027_manual_tasks.sql: a task may be created without a proposal (owner 2026-12-04)
--
-- The task table is rebuilt so proposal_id becomes nullable and every row says
-- how it was born. A proposal-born task keeps its strict one-to-one proposal
-- link; a manually created task has no proposal at all. The CHECKs make the two
-- states mutually exclusive, so a row cannot claim one origin while carrying
-- the other's identity.
--
-- This is applied in its own atomic window (backend/db/migrations.py) with
-- foreign keys off: the six child tables (approval_request, notification,
-- task_affected_vertical, task_assignee, task_attribute, task_history) keep
-- referencing "task" while the old table is dropped and the rebuilt one takes
-- its name. The runner runs PRAGMA foreign_key_check before COMMIT.

CREATE TABLE task_new (
    id INTEGER PRIMARY KEY,
    proposal_id INTEGER UNIQUE,
    origin TEXT NOT NULL DEFAULT 'PROPOSAL',
    task_type TEXT NOT NULL,
    source_vertical_id INTEGER NOT NULL,
    responsible_vertical_id INTEGER NOT NULL,
    creator_id INTEGER NOT NULL,
    description TEXT NOT NULL,
    assignment_mode TEXT NOT NULL,
    people_needed INTEGER,
    people_needed_unlimited INTEGER NOT NULL DEFAULT 0,
    approval_state TEXT NOT NULL DEFAULT 'NOT_REQUIRED',
    cancellation TEXT NOT NULL DEFAULT 'ACTIVE',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    CHECK (origin IN ('PROPOSAL', 'MANUAL')),
    CHECK ((origin = 'PROPOSAL') = (proposal_id IS NOT NULL)),
    CHECK (task_type IN ('INTERNAL', 'CROSS_VERTICAL')),
    CHECK (assignment_mode IN ('EXPLICIT', 'OPEN')),
    CHECK (approval_state IN ('NOT_REQUIRED', 'PENDING', 'APPROVED', 'DENIED')),
    CHECK (cancellation IN ('ACTIVE', 'CANCELLED')),
    CHECK ((task_type = 'INTERNAL' AND responsible_vertical_id = source_vertical_id)
        OR (task_type = 'CROSS_VERTICAL' AND responsible_vertical_id != source_vertical_id)),
    CHECK (people_needed IS NULL OR people_needed > 0),
    CHECK (people_needed_unlimited IN (0, 1)),
    CHECK (people_needed_unlimited = 0 OR people_needed IS NULL),
    CHECK (assignment_mode != 'OPEN' OR ((people_needed IS NULL) = (people_needed_unlimited = 1))),
    CHECK (assignment_mode != 'EXPLICIT' OR (people_needed IS NULL AND people_needed_unlimited = 0)),
    CHECK (version >= 1),
    CHECK (length(trim(description)) > 0),
    CHECK (length(trim(created_at)) > 0),
    FOREIGN KEY (proposal_id) REFERENCES proposal (id) ON DELETE RESTRICT,
    FOREIGN KEY (source_vertical_id) REFERENCES vertical (id) ON DELETE RESTRICT,
    FOREIGN KEY (responsible_vertical_id) REFERENCES vertical (id) ON DELETE RESTRICT,
    FOREIGN KEY (creator_id) REFERENCES person (id) ON DELETE RESTRICT
);

INSERT INTO task_new (id, proposal_id, origin, task_type, source_vertical_id,
                      responsible_vertical_id, creator_id, description,
                      assignment_mode, people_needed, people_needed_unlimited,
                      approval_state, cancellation, version, created_at)
SELECT id, proposal_id, 'PROPOSAL', task_type, source_vertical_id,
       responsible_vertical_id, creator_id, description, assignment_mode,
       people_needed, people_needed_unlimited, approval_state, cancellation,
       version, created_at
FROM task;

DROP TABLE task;
ALTER TABLE task_new RENAME TO task;
