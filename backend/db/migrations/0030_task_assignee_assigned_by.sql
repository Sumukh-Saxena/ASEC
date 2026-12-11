-- 0030_task_assignee_assigned_by.sql: remember who assigned an explicit task
-- (Feature 1, FR-TSK-01/03/16).
--
-- The column is nullable: an OPEN place is claimed, not assigned, and a
-- historical row may have no recorded actor. The backfill reads only real
-- ``assignee`` history rows (reassignment) and never falls back to
-- ``task.creator_id``: the creator is not necessarily the person who picked the
-- assignee (owner decision 2026-12-11).

ALTER TABLE task_assignee
    ADD COLUMN assigned_by_person_id INTEGER NULL
    REFERENCES person (id) ON DELETE RESTRICT;

UPDATE task_assignee
SET assigned_by_person_id = (
    SELECT h.actor_person_id
    FROM task_history AS h
    WHERE h.task_id = task_assignee.task_id
      AND h.field_name = 'assignee'
      AND CAST(h.new_value AS INTEGER) = task_assignee.person_id
      AND h.actor_person_id IS NOT NULL
    ORDER BY h.id DESC
    LIMIT 1
)
WHERE EXISTS (
    SELECT 1
    FROM task AS t
    WHERE t.id = task_assignee.task_id
      AND t.assignment_mode = 'EXPLICIT'
);
