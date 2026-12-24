-- 0044_leave_requests.sql (Slice 4; OD-F-7, FR-ROS-07):
-- Volunteer request to leave a single vertical; their AH in that vertical
-- is the sole decider. Blocked while unfinished tasks remain.

CREATE TABLE vertical_leave_request (
    id            INTEGER PRIMARY KEY,
    person_id     INTEGER NOT NULL REFERENCES person(id) ON DELETE RESTRICT,
    vertical_id   INTEGER NOT NULL REFERENCES vertical(id) ON DELETE RESTRICT,
    manager_id    INTEGER NOT NULL REFERENCES person(id) ON DELETE RESTRICT,
    status        TEXT NOT NULL DEFAULT 'PENDING',
    reason        TEXT NULL,
    requested_at  TEXT NOT NULL,
    decided_by    INTEGER NULL REFERENCES person(id) ON DELETE RESTRICT,
    decided_at    TEXT NULL,
    decision_note TEXT NULL,
    CHECK (status IN ('PENDING', 'APPROVED', 'DECLINED', 'CLOSED'))
);

CREATE UNIQUE INDEX idx_leave_request_pending_unique
    ON vertical_leave_request (person_id, vertical_id)
    WHERE status = 'PENDING';

CREATE INDEX idx_leave_request_manager_pending
    ON vertical_leave_request (manager_id, status);
