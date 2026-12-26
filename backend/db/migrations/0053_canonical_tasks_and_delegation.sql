-- 0053_canonical_tasks_and_delegation.sql:
-- Unify festival and vertical tasks into one canonical task system and add
-- hierarchical delegation records (owner decision 2026-12-26).
--
-- * Rebuild task so FESTIVAL tasks have NULL vertical ids and every task has
--   an updated_at column. Existing vertical tasks are copied unchanged.
-- * Migrate festival_task rows into task/task_assignee preserving creators,
--   assignees, descriptions, work statuses, cancellation, timestamps and
--   history. Colliding ids are avoided by allocating max(task.id) + old id.
-- * Migrate festival_task_history into task_history and add a synthetic
--   TASK_CREATED row per migrated task.
-- * Rebuild notification without the legacy festival_task columns, remapping
--   festival-task notifications to the canonical task id while preserving
--   dedupe keys, delivery state and claim leases.
-- * Drop the legacy festival_task/festival_task_history tables.
-- * Add append-only task_delegation / task_delegation_history tables.

CREATE TEMP TABLE _legacy_festival_task_map (
    old_id INTEGER PRIMARY KEY,
    new_id INTEGER NOT NULL UNIQUE
);

INSERT INTO _legacy_festival_task_map (old_id, new_id)
SELECT ft.id, COALESCE((SELECT MAX(id) FROM task), 0) + ft.id
FROM festival_task AS ft;

CREATE TABLE task_new (
    id INTEGER PRIMARY KEY,
    proposal_id INTEGER UNIQUE,
    origin TEXT NOT NULL DEFAULT 'PROPOSAL',
    task_type TEXT NOT NULL,
    source_vertical_id INTEGER,
    responsible_vertical_id INTEGER,
    creator_id INTEGER NOT NULL,
    description TEXT NOT NULL,
    assignment_mode TEXT NOT NULL,
    people_needed INTEGER,
    people_needed_unlimited INTEGER NOT NULL DEFAULT 0,
    approval_state TEXT NOT NULL DEFAULT 'NOT_REQUIRED',
    cancellation TEXT NOT NULL DEFAULT 'ACTIVE',
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT,
    legacy_festival_task_id INTEGER UNIQUE,
    CHECK (origin IN ('PROPOSAL', 'MANUAL')),
    CHECK ((origin = 'PROPOSAL') = (proposal_id IS NOT NULL)),
    CHECK (task_type IN ('INTERNAL', 'CROSS_VERTICAL', 'FESTIVAL')),
    CHECK (assignment_mode IN ('EXPLICIT', 'OPEN')),
    CHECK (approval_state IN ('NOT_REQUIRED', 'PENDING', 'APPROVED', 'DENIED')),
    CHECK (cancellation IN ('ACTIVE', 'CANCELLED')),
    CHECK (
        (task_type = 'INTERNAL'
            AND source_vertical_id IS NOT NULL
            AND responsible_vertical_id IS NOT NULL
            AND responsible_vertical_id = source_vertical_id)
        OR (task_type = 'CROSS_VERTICAL'
            AND source_vertical_id IS NOT NULL
            AND responsible_vertical_id IS NOT NULL
            AND responsible_vertical_id != source_vertical_id)
        OR (task_type = 'FESTIVAL'
            AND origin = 'MANUAL' AND assignment_mode = 'EXPLICIT'
            AND approval_state = 'NOT_REQUIRED'
            AND source_vertical_id IS NULL
            AND responsible_vertical_id IS NULL)
    ),
    CHECK (people_needed IS NULL OR people_needed > 0),
    CHECK (people_needed_unlimited IN (0, 1)),
    CHECK (people_needed_unlimited = 0 OR people_needed IS NULL),
    CHECK (assignment_mode != 'OPEN' OR ((people_needed IS NULL) = (people_needed_unlimited = 1))),
    CHECK (assignment_mode != 'EXPLICIT' OR (people_needed IS NULL AND people_needed_unlimited = 0)),
    CHECK (version >= 1),
    CHECK (length(trim(description)) > 0),
    CHECK (length(trim(created_at)) > 0),
    CHECK (updated_at IS NULL OR length(trim(updated_at)) > 0),
    CHECK (legacy_festival_task_id IS NULL OR task_type = 'FESTIVAL'),
    FOREIGN KEY (proposal_id) REFERENCES proposal (id) ON DELETE RESTRICT,
    FOREIGN KEY (source_vertical_id) REFERENCES vertical (id) ON DELETE RESTRICT,
    FOREIGN KEY (responsible_vertical_id) REFERENCES vertical (id) ON DELETE RESTRICT,
    FOREIGN KEY (creator_id) REFERENCES person (id) ON DELETE RESTRICT
);

INSERT INTO task_new (
    id, proposal_id, origin, task_type, source_vertical_id,
    responsible_vertical_id, creator_id, description, assignment_mode,
    people_needed, people_needed_unlimited, approval_state, cancellation,
    version, created_at, updated_at
)
SELECT
    id, proposal_id, origin, task_type, source_vertical_id,
    responsible_vertical_id, creator_id, description, assignment_mode,
    people_needed, people_needed_unlimited, approval_state, cancellation,
    version, created_at, created_at
FROM task;

INSERT INTO task_new (
    id, proposal_id, origin, task_type, source_vertical_id,
    responsible_vertical_id, creator_id, description, assignment_mode,
    people_needed, people_needed_unlimited, approval_state, cancellation,
    version, created_at, updated_at, legacy_festival_task_id
)
SELECT
    m.new_id, NULL, 'MANUAL', 'FESTIVAL', NULL, NULL, ft.assigner_person_id,
    ft.description, 'EXPLICIT', NULL, 0, 'NOT_REQUIRED',
    CASE WHEN ft.status = 'CANCELLED' THEN 'CANCELLED' ELSE 'ACTIVE' END,
    1, ft.created_at, ft.updated_at, ft.id
FROM festival_task AS ft
JOIN _legacy_festival_task_map AS m ON m.old_id = ft.id;

DROP TABLE task;
ALTER TABLE task_new RENAME TO task;

INSERT INTO task_assignee (
    task_id, person_id, agreement, agreed_at, work_status, cancelled,
    added_at, assigned_by_person_id
)
SELECT
    m.new_id,
    ft.assignee_person_id,
    'ACCEPTED',
    ft.created_at,
    CASE
        WHEN ft.status = 'CANCELLED' THEN COALESCE(
            (
                SELECT h.new_value
                FROM festival_task_history AS h
                WHERE h.festival_task_id = ft.id
                  AND h.new_value IN ('NOT_STARTED', 'IN_PROGRESS', 'COMPLETED')
                ORDER BY h.changed_at DESC, h.id DESC
                LIMIT 1
            ),
            'NOT_STARTED'
        )
        ELSE ft.status
    END,
    CASE WHEN ft.status = 'CANCELLED' THEN 1 ELSE 0 END,
    ft.created_at,
    ft.assigner_person_id
FROM festival_task AS ft
JOIN _legacy_festival_task_map AS m ON m.old_id = ft.id;

INSERT INTO task_history (
    task_id, field_name, old_value, new_value, changed_at, actor_person_id,
    actor_model_id, actor_model_version, actor_role, actor_vertical_id, reason
)
SELECT
    m.new_id,
    'TASK_CREATED',
    NULL,
    'ACTIVE',
    ft.created_at,
    ft.assigner_person_id,
    NULL,
    NULL,
    p.role,
    NULL,
    'FESTIVAL_TASK_MIGRATED'
FROM festival_task AS ft
JOIN _legacy_festival_task_map AS m ON m.old_id = ft.id
JOIN person AS p ON p.id = ft.assigner_person_id
ORDER BY ft.created_at, ft.id;

CREATE TEMP TABLE _legacy_festival_history_map (
    old_id INTEGER PRIMARY KEY,
    new_id INTEGER NOT NULL UNIQUE
);

INSERT INTO _legacy_festival_history_map (old_id, new_id)
SELECT id, COALESCE((SELECT MAX(id) FROM task_history), 0) + id
FROM festival_task_history;

INSERT INTO task_history (
    id, task_id, field_name, old_value, new_value, changed_at, actor_person_id,
    actor_model_id, actor_model_version, actor_role, actor_vertical_id, reason
)
SELECT
    mh.new_id,
    m.new_id,
    CASE WHEN h.new_value = 'CANCELLED' THEN 'cancellation' ELSE 'work_status' END,
    h.old_value,
    CASE
        WHEN h.new_value = 'CANCELLED' THEN 'CANCELLED'
        ELSE h.new_value
    END,
    h.changed_at,
    h.actor_person_id,
    NULL,
    NULL,
    h.actor_role,
    h.actor_vertical_id,
    COALESCE(h.reason, 'FESTIVAL_TASK_MIGRATION')
FROM festival_task_history AS h
JOIN _legacy_festival_task_map AS m ON m.old_id = h.festival_task_id
JOIN _legacy_festival_history_map AS mh ON mh.old_id = h.id
ORDER BY h.changed_at, h.id;

-- Preserve cancellation metadata even when an older row had no history.
INSERT INTO task_history (
    task_id, field_name, old_value, new_value, changed_at, actor_person_id,
    actor_role, reason
)
SELECT m.new_id, 'cancellation', 'ACTIVE', 'CANCELLED', ft.cancelled_at,
       ft.cancelled_by_person_id, p.role,
       COALESCE(ft.cancellation_reason, 'FESTIVAL_TASK_MIGRATION')
FROM festival_task AS ft
JOIN _legacy_festival_task_map AS m ON m.old_id = ft.id
JOIN person AS p ON p.id = ft.cancelled_by_person_id
WHERE ft.status = 'CANCELLED' AND NOT EXISTS (
    SELECT 1 FROM festival_task_history AS h
    WHERE h.festival_task_id = ft.id AND h.new_value = 'CANCELLED'
);

CREATE TABLE notification_new (
    id                       INTEGER PRIMARY KEY,
    event_type               TEXT NOT NULL,
    recipient_person_id      INTEGER NOT NULL,
    dedupe_key               TEXT NOT NULL UNIQUE,
    proposal_id              INTEGER,
    task_id                  INTEGER,
    task_history_id          INTEGER REFERENCES task_history (id) ON DELETE RESTRICT,
    approval_request_id      INTEGER,
    announcement_id          INTEGER,
    leave_request_id         INTEGER
        REFERENCES vertical_leave_request (id) ON DELETE RESTRICT,
    subject_person_id        INTEGER
        REFERENCES person (id) ON DELETE RESTRICT,
    delivery_state           TEXT NOT NULL DEFAULT 'PENDING',
    created_at               TEXT NOT NULL,
    claimed_at               TEXT
        CHECK (claimed_at IS NULL OR length(trim(claimed_at)) > 0),
    CHECK (
        (proposal_id IS NOT NULL) + (task_id IS NOT NULL)
        + (approval_request_id IS NOT NULL) + (announcement_id IS NOT NULL)
        + (leave_request_id IS NOT NULL) + (subject_person_id IS NOT NULL) = 1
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
    FOREIGN KEY (announcement_id) REFERENCES announcement (id) ON DELETE RESTRICT
);

INSERT INTO notification_new (
    id, event_type, recipient_person_id, dedupe_key, proposal_id, task_id, task_history_id,
    approval_request_id, announcement_id, leave_request_id, subject_person_id,
    delivery_state, created_at, claimed_at
)
SELECT
    n.id, n.event_type, n.recipient_person_id, n.dedupe_key, n.proposal_id,
    COALESCE(n.task_id, m.new_id), mh.new_id, n.approval_request_id, n.announcement_id,
    n.leave_request_id, n.subject_person_id, n.delivery_state, n.created_at,
    CASE
        WHEN n.claimed_at IS NULL OR length(trim(n.claimed_at)) = 0 THEN NULL
        ELSE n.claimed_at
    END
FROM notification AS n
LEFT JOIN _legacy_festival_task_map AS m ON m.old_id = n.festival_task_id
LEFT JOIN _legacy_festival_history_map AS mh ON mh.old_id = n.festival_task_history_id;

DROP TABLE notification;
ALTER TABLE notification_new RENAME TO notification;

CREATE INDEX ix_notification_delivery_state
    ON notification (delivery_state, claimed_at);

DROP TABLE festival_task_history;
DROP TABLE festival_task;
DROP TABLE _legacy_festival_task_map;
DROP TABLE _legacy_festival_history_map;

CREATE TABLE task_delegation (
    id INTEGER PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES task (id) ON DELETE RESTRICT,
    parent_delegation_id INTEGER
        REFERENCES task_delegation (id) ON DELETE RESTRICT,
    root_assignment_id INTEGER NOT NULL REFERENCES task_assignee (id) ON DELETE RESTRICT,
    original_creator_id INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    original_assignee_id INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    delegated_by_person_id INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    delegated_to_person_id INTEGER NOT NULL
        REFERENCES person (id) ON DELETE RESTRICT,
    vertical_id INTEGER REFERENCES vertical (id) ON DELETE RESTRICT,
    agreement TEXT NOT NULL DEFAULT 'AWAITING',
    agreed_at TEXT,
    work_status TEXT NOT NULL DEFAULT 'NOT_STARTED',
    cancelled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    client_request_id TEXT,
    reassigned_from_delegation_id INTEGER
        REFERENCES task_delegation (id) ON DELETE RESTRICT,
    CHECK (agreement IN ('AWAITING', 'ACCEPTED', 'DENIED')),
    CHECK (work_status IN ('NOT_STARTED', 'IN_PROGRESS', 'COMPLETED')),
    CHECK (cancelled IN (0, 1)),
    CHECK (delegated_by_person_id != delegated_to_person_id),
    CHECK (
        (agreement = 'AWAITING' AND agreed_at IS NULL)
        OR (agreement != 'AWAITING'
            AND agreed_at IS NOT NULL
            AND length(trim(agreed_at)) > 0)
    ),
    CHECK (length(trim(created_at)) > 0),
    CHECK (length(trim(updated_at)) > 0),
    CHECK (client_request_id IS NULL OR length(trim(client_request_id)) > 0)
);

CREATE INDEX ix_task_delegation_task
    ON task_delegation (task_id, id);

CREATE INDEX ix_task_delegation_parent
    ON task_delegation (parent_delegation_id, id);

CREATE INDEX ix_task_delegation_root_assignment
    ON task_delegation (root_assignment_id, id);

CREATE INDEX ix_task_delegation_to
    ON task_delegation (delegated_to_person_id, id);

CREATE INDEX ix_task_delegation_by
    ON task_delegation (delegated_by_person_id, id);

CREATE UNIQUE INDEX ux_task_delegation_idempotent
    ON task_delegation (
        delegated_by_person_id, client_request_id, delegated_to_person_id
    )
    WHERE client_request_id IS NOT NULL;

CREATE UNIQUE INDEX ux_task_delegation_active_recipient
    ON task_delegation (task_id, delegated_to_person_id)
    WHERE cancelled = 0 AND agreement != 'DENIED' AND work_status != 'COMPLETED';

CREATE TABLE task_delegation_history (
    id INTEGER PRIMARY KEY,
    delegation_id INTEGER NOT NULL
        REFERENCES task_delegation (id) ON DELETE RESTRICT,
    task_id INTEGER NOT NULL REFERENCES task (id) ON DELETE RESTRICT,
    field_name TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    changed_at TEXT NOT NULL,
    actor_person_id INTEGER NOT NULL REFERENCES person (id) ON DELETE RESTRICT,
    actor_role TEXT NOT NULL,
    actor_vertical_id INTEGER REFERENCES vertical (id) ON DELETE RESTRICT,
    reason TEXT NOT NULL,
    CHECK (length(trim(field_name)) > 0),
    CHECK (length(trim(changed_at)) > 0),
    CHECK (length(trim(actor_role)) > 0),
    CHECK (length(trim(reason)) > 0)
);

CREATE INDEX ix_task_delegation_history_delegation
    ON task_delegation_history (delegation_id, id);

CREATE TRIGGER task_delegation_history_no_update
BEFORE UPDATE ON task_delegation_history
FOR EACH ROW BEGIN
    SELECT RAISE(ABORT, 'task_delegation_history_append_only');
END;

CREATE TRIGGER task_delegation_history_no_delete
BEFORE DELETE ON task_delegation_history
FOR EACH ROW BEGIN
    SELECT RAISE(ABORT, 'task_delegation_history_append_only');
END;
