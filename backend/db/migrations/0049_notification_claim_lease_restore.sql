-- 0049_notification_claim_lease_restore.sql:
-- Forward migration restoring ix_notification_delivery_state and the claimed_at
-- non-blank CHECK constraint lost when 0047 rebuilt the notification table.

CREATE TABLE notification_new (
    id                       INTEGER PRIMARY KEY,
    event_type               TEXT NOT NULL,
    recipient_person_id      INTEGER NOT NULL,
    dedupe_key               TEXT NOT NULL UNIQUE,
    proposal_id              INTEGER,
    task_id                  INTEGER,
    approval_request_id      INTEGER,
    announcement_id          INTEGER,
    festival_task_id         INTEGER,
    festival_task_history_id INTEGER
        REFERENCES festival_task_history (id) ON DELETE RESTRICT,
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
        + (festival_task_id IS NOT NULL) + (leave_request_id IS NOT NULL)
        + (subject_person_id IS NOT NULL) = 1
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
    festival_task_history_id, leave_request_id, subject_person_id,
    delivery_state, created_at, claimed_at
)
SELECT
    id, event_type, recipient_person_id, dedupe_key, proposal_id, task_id,
    approval_request_id, announcement_id, festival_task_id,
    festival_task_history_id, leave_request_id, subject_person_id,
    delivery_state, created_at,
    CASE WHEN claimed_at IS NULL OR length(trim(claimed_at)) = 0 THEN NULL ELSE claimed_at END
FROM notification;

DROP TABLE notification;
ALTER TABLE notification_new RENAME TO notification;

CREATE INDEX ix_notification_delivery_state
    ON notification (delivery_state, claimed_at);
