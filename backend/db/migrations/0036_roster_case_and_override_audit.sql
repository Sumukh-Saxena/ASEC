-- 0036: case-insensitive roll uniqueness and audited rounded-ID overrides.
-- FR-ROS-01/03, FR-AUT-05, NFR-SEC-03/06. Roll spelling is preserved; the
-- unique index only makes comparisons case-insensitive. Audit rows carry a
-- CSV row number and issue code, never a roster value.

CREATE UNIQUE INDEX person_roll_number_nocase
    ON person (roll_number COLLATE NOCASE);

CREATE TABLE roster_override_audit (
    id INTEGER PRIMARY KEY,
    row_number INTEGER NOT NULL,
    issue_code TEXT NOT NULL,
    override_flag TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    CHECK (row_number >= 2),
    CHECK (issue_code = 'DISCORD_ID_ROUNDED'),
    CHECK (override_flag = '--allow-rounded-discord-id'),
    CHECK (length(trim(applied_at)) > 0)
);
