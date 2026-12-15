-- 0035: separate coordination records for cross-vertical task escalations.
-- SRS FR-XV-03..06; SPEC §5.5 and §10. Task/approval state stays authoritative
-- in the existing tables; an escalation only records coordination.

CREATE TABLE task_escalation (
    id INTEGER PRIMARY KEY,
    task_id INTEGER NOT NULL UNIQUE REFERENCES task (id) ON DELETE RESTRICT,
    approval_request_id INTEGER UNIQUE
        REFERENCES approval_request (id) ON DELETE RESTRICT,
    reason TEXT,
    raised_by_person_id INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'ESCALATED_TO_FCO',
    raised_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    handler_person_id INTEGER REFERENCES person (id) ON DELETE RESTRICT,
    CHECK (reason IS NULL OR length(trim(reason)) > 0),
    CONSTRAINT task_escalation_status_known CHECK (status IN (
        'ESCALATED_TO_FCO', 'RECEIVED', 'UNDER_REVIEW',
        'COORDINATION_IN_PROGRESS', 'RESOLVED'
    )),
    CHECK (length(trim(raised_at)) > 0),
    CHECK (length(trim(updated_at)) > 0)
);

CREATE INDEX task_escalation_status_time
    ON task_escalation (status, raised_at, id);

CREATE TABLE task_escalation_action (
    id INTEGER PRIMARY KEY,
    escalation_id INTEGER NOT NULL
        REFERENCES task_escalation (id) ON DELETE RESTRICT,
    action_type TEXT NOT NULL,
    old_status TEXT,
    new_status TEXT,
    details TEXT,
    actor_person_id INTEGER NOT NULL REFERENCES person (id) ON DELETE RESTRICT,
    actor_role TEXT NOT NULL,
    actor_vertical_id INTEGER REFERENCES vertical (id) ON DELETE RESTRICT,
    acted_at TEXT NOT NULL,
    CHECK (action_type IN (
        'RAISED', 'STATUS_CHANGED', 'COORDINATION_NOTE', 'APPROVAL_DECISION'
    )),
    CHECK (old_status IS NULL OR old_status IN (
        'ESCALATED_TO_FCO', 'RECEIVED', 'UNDER_REVIEW',
        'COORDINATION_IN_PROGRESS', 'RESOLVED'
    )),
    CHECK (new_status IS NULL OR new_status IN (
        'ESCALATED_TO_FCO', 'RECEIVED', 'UNDER_REVIEW',
        'COORDINATION_IN_PROGRESS', 'RESOLVED'
    )),
    CHECK (details IS NULL OR length(trim(details)) > 0),
    CHECK (length(trim(actor_role)) > 0),
    CHECK (length(trim(acted_at)) > 0)
);

CREATE INDEX task_escalation_action_time
    ON task_escalation_action (escalation_id, acted_at, id);

CREATE TRIGGER task_escalation_action_no_update
BEFORE UPDATE ON task_escalation_action
FOR EACH ROW BEGIN
    SELECT RAISE(ABORT, 'task_escalation_action_append_only');
END;

CREATE TRIGGER task_escalation_action_no_delete
BEFORE DELETE ON task_escalation_action
FOR EACH ROW BEGIN
    SELECT RAISE(ABORT, 'task_escalation_action_append_only');
END;
