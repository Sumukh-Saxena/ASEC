-- 0038: escalation title and optional description. Batch 2.
-- task_escalation.reason keeps existing rows as the optional description.
-- Existing rows are backfilled with the first 120 characters of the reason,
-- else the linked task description, else "Escalation". New rows and edits are
-- guarded by triggers so the title cannot be null, blank or longer than 120.

ALTER TABLE task_escalation ADD COLUMN title TEXT;

UPDATE task_escalation
SET title = COALESCE(
    NULLIF(substr(trim(COALESCE(reason, '')), 1, 120), ''),
    NULLIF(
        substr(
            trim(COALESCE(
                (SELECT t.description FROM task AS t
                 WHERE t.id = task_escalation.task_id),
                ''
            )),
            1,
            120
        ),
        ''
    ),
    'Escalation'
);

CREATE TRIGGER task_escalation_title_valid_insert
BEFORE INSERT ON task_escalation
FOR EACH ROW
WHEN NEW.title IS NULL
    OR length(trim(NEW.title)) < 1
    OR length(trim(NEW.title)) > 120
BEGIN
    SELECT RAISE(ABORT, 'task_escalation_title_invalid');
END;

CREATE TRIGGER task_escalation_title_valid_update
BEFORE UPDATE OF title ON task_escalation
FOR EACH ROW
WHEN NEW.title IS NULL
    OR length(trim(NEW.title)) < 1
    OR length(trim(NEW.title)) > 120
BEGIN
    SELECT RAISE(ABORT, 'task_escalation_title_invalid');
END;
