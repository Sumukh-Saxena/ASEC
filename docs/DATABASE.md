# Database, roster and recovery

Each festival edition owns an independent SQLite database. The backend applies forward-only, checksummed migrations; the selected deployment profile identifies the database and external backup directory. Never use one festival database for another edition.

## Roster and verticals

Create and review verticals before loading leaders. The vertical CSV is `id,name`. The leader CSV uses `roll_number,name,discord_user_id,phone,role,reports_to_roll_number,verticals,active`; current validation allows optional Discord IDs and nullable phone where the role/onboarding flow permits. Format roll numbers, phone numbers and Discord IDs as text in spreadsheets. The six roles are Admin, Head, AH, Volunteer, FC and FCO. Dynamic volunteers may be added or removed by an authorized AH in their own vertical; membership removal unassigns unfinished work safely and revokes access when the person has no active vertical. The backend is authoritative. Use dry-run validation before every import; never put real roster files in Git.

Core commands (paths are external to the repository):

```powershell
python -m backend vertical-load <verticals.csv> --db <database> --commit
python -m backend roster-check <leaders.csv> --db <database>
python -m backend roster-load <leaders.csv> --db <database> --commit
```

An initial leader roster import is not a mechanism for routine volunteer updates. AHs add/remove volunteers through the supported team workflow. Existing volunteers may be attached to another vertical without replacing their saved identity details; removed people are retained rather than hard-deleted. Active phone uniqueness and reporting-chain rules are enforced by the backend.

Use `roster-correct` only for its supported audited correction; do not edit identity or membership tables directly. Current CLI validation and role-chain rules are implemented in the backend and must be checked against a fresh `--help` before operating.

## Backup and restoration

Stop all database users for offline maintenance. Create an online SQLite backup using the backend command, verify it and retain its manifest. Never copy only the main database file while WAL is active. Restore to a new path, verify the restored database, then explicitly switch profile configuration. Managed imports sanitize session and provider state and assign a new deployment identity. Older raw restores are refused by managed mode unless the guarded adoption workflow establishes identity. Testing profiles cannot adopt unidentified data.

Before a production migration: take and verify a backup, inspect pending migrations, run migration while services are stopped, and verify health before resuming. Failed migration is not permission to overwrite the live DB automatically. Keep the old verified backup and restore to a separate path for review.

## Reset and retention

Reset only a disposable synthetic testing database, only after API and delivery stop, and only with the exact edition confirmation token. Never use reset against production or real festival data. Retention and post-festival deletion are governed by SRS DR-07 and the configured deployment policy; backups, exports and off-host copies are in scope for retention. An operator must verify all copies before recording cleanup as complete.\n