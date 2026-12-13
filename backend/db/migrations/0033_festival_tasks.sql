-- 0033_festival_tasks.sql: festival-level tasks assigned by an FC (S2c).
--
-- SPEC §4.6 / §5.8 and SRS FR-TSK-11: FCs assign festival-level tasks to active
-- Heads and FCOs. These rows are deliberately separate from the vertical
-- ``task``/``task_assignee`` workflow (which requires vertical ids and encodes
-- proposal approvals), so no vertical task or membership is created or
-- bypassed. Every status/cancellation change is append-only history.
--
-- The notification rebuild adds the fifth subject (festival_task_id) while
-- preserving the exactly-one-subject invariant and the existing rows, attempt
-- ledger and read receipts (FR-NOT-01/04/05, DR-01).

PRAGMA defer_foreign_keys = ON;

CREATE TABLE festival_task (
    id                     INTEGER PRIMARY KEY,
    assigner_person_id     INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    assignee_person_id     INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    description            TEXT NOT NULL,
    status                 TEXT NOT NULL DEFAULT 'NOT_STARTED',
    cancellation_reason    TEXT,
    cancelled_by_person_id INTEGER
        REFERENCES person (id) ON DELETE RESTRICT,
    cancelled_at           TEXT,
    created_at             TEXT NOT NULL,
    updated_at             TEXT NOT NULL,
    CHECK (length(trim(description)) > 0),
    CHECK (status IN ('NOT_STARTED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')),
    CHECK (assigner_person_id <> assignee_person_id),
    CHECK (cancellation_reason IS NULL OR length(trim(cancellation_reason)) > 0),
    CHECK (length(trim(created_at)) > 0),
    CHECK (length(trim(updated_at)) > 0),
    CHECK (
        (status = 'CANCELLED'
            AND cancelled_by_person_id IS NOT NULL
            AND cancelled_at IS NOT NULL
            AND length(trim(cancelled_at)) > 0)
        OR (status <> 'CANCELLED'
            AND cancelled_by_person_id IS NULL
            AND cancelled_at IS NULL)
    )
);

CREATE INDEX festival_task_assigner_time
    ON festival_task (assigner_person_id, created_at);

CREATE INDEX festival_task_assignee_time
    ON festival_task (assignee_person_id, created_at);

CREATE TABLE festival_task_history (
    id                 INTEGER PRIMARY KEY,
    festival_task_id   INTEGER NOT NULL
        REFERENCES festival_task (id) ON DELETE RESTRICT,
    field_name         TEXT NOT NULL,
    old_value          TEXT,
    new_value          TEXT NOT NULL,
    reason             TEXT,
    changed_at         TEXT NOT NULL,
    actor_person_id    INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    actor_role         TEXT NOT NULL,
    actor_vertical_id  INTEGER
        REFERENCES vertical (id) ON DELETE RESTRICT,
    CHECK (field_name = 'status'),
    CHECK (length(trim(new_value)) > 0),
    CHECK (reason IS NULL OR length(trim(reason)) > 0),
    CHECK (length(trim(changed_at)) > 0),
    CHECK (length(trim(actor_role)) > 0)
);

CREATE INDEX festival_task_history_task_time
    ON festival_task_history (festival_task_id, changed_at);

CREATE TABLE notification_new (
    id                  INTEGER PRIMARY KEY,
    event_type          TEXT NOT NULL,
    recipient_person_id INTEGER NOT NULL,
    dedupe_key          TEXT NOT NULL UNIQUE,
    proposal_id         INTEGER,
    task_id             INTEGER,
    approval_request_id INTEGER,
    announcement_id     INTEGER,
    festival_task_id    INTEGER,
    festival_task_history_id INTEGER
        REFERENCES festival_task_history (id) ON DELETE RESTRICT,
    delivery_state      TEXT NOT NULL DEFAULT 'PENDING',
    created_at          TEXT NOT NULL,
    CHECK (
        (proposal_id IS NOT NULL) + (task_id IS NOT NULL)
        + (approval_request_id IS NOT NULL) + (announcement_id IS NOT NULL)
        + (festival_task_id IS NOT NULL) = 1
    ),
    CHECK (length(trim(event_type)) > 0),
    CHECK (length(trim(dedupe_key)) > 0),
    CHECK (length(trim(delivery_state)) > 0),
    CHECK (length(trim(created_at)) > 0),
    FOREIGN KEY (recipient_person_id) REFERENCES person (id) ON DELETE RESTRICT,
    FOREIGN KEY (proposal_id) REFERENCES proposal (id) ON DELETE RESTRICT,
    FOREIGN KEY (task_id) REFERENCES task (id) ON DELETE RESTRICT,
    FOREIGN KEY (approval_request_id) REFERENCES approval_request (id)
        ON DELETE RESTRICT,
    FOREIGN KEY (announcement_id) REFERENCES announcement (id) ON DELETE RESTRICT,
    FOREIGN KEY (festival_task_id) REFERENCES festival_task (id)
        ON DELETE RESTRICT
);

INSERT INTO notification_new (
    id, event_type, recipient_person_id, dedupe_key, proposal_id, task_id,
    approval_request_id, announcement_id, festival_task_id,
    festival_task_history_id, delivery_state, created_at
)
SELECT
    id, event_type, recipient_person_id, dedupe_key, proposal_id, task_id,
    approval_request_id, announcement_id, NULL, NULL, delivery_state, created_at
FROM notification;

DROP TABLE notification;
ALTER TABLE notification_new RENAME TO notification;
