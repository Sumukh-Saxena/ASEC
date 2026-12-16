# Roster loading and the fake development roster

Status: implemented (C10/C6), uncommitted at the time of writing. Authority:
`docs/SRS.md`, `docs/DECISIONS.md`, `AGENTS.md`. This document is operator
guidance; it does not add or change a requirement.

Related requirements: FR-ROS-01, FR-ROS-02, FR-ROS-03, FR-AUT-05, FR-AUT-07,
FR-ING-09, NFR-SEC-03, NFR-SEC-04, NFR-SEC-06, EIR-03, O12-4.

The roster is loaded by script before the festival. There is no roster API.
A wrong role grants wrong authority, a wrong Discord id sends a sign-in code to
the wrong person, and a broken reporting line breaks hierarchy visibility.
The loader therefore validates the whole file first, reports every problem by
CSV row number and issue code, and writes nothing unless every row is valid.
After loading, the narrow `roster-correct` command can correct one person's
Discord id with an append-only audit row and credential revocation; it does not
replace the one-time roster load or add a roster API.

## 1. Boundaries

- The CSV file and the target database must live **outside** the repository.
  The loader refuses a path inside the repository before reading or writing.
- Validation and load messages contain a **CSV row number and an issue code
  only**. They never contain a roll number, name, phone, Discord id or any
  other roster value, so a failed run is safe to paste into an issue.
  Confirmed per-row overrides are printed as `override row N: CODE` only.
- `roster-load` refuses a non-empty `person` table. The MVP loads the roster
  once into a fresh database (see the assumption in §8).
- The load runs in one transaction. A failure mid-load rolls everything back.
- Institute roll numbers are masked before AI calls as a project safeguard, in
  addition to the SRS-required phone/email/government-id masking.
- `roster-correct` is dry-run by default, changes only `person.discord_user_id`
  on commit, and appends an immutable `person_correction` audit row containing
  masked and hashed old/new ids (never raw ids). The same transaction revokes
  that person's active sessions and pending OTP challenges. Its output contains
  counts and codes only: never the roll number, old/new Discord id or reason.

## 2. CSV schema

The header must match exactly, in this order (UTF-8, optional BOM):

```text
roll_number,name,discord_user_id,phone,role,reports_to_roll_number,verticals,active
```

| Column | Rule |
|---|---|
| `roll_number` | Required, trimmed, unique case-insensitively after trimming. The trimmed spelling and original letter case are stored. Sign-in trims and matches case-insensitively (FR-ROS-03). |
| `name` | Required. |
| `discord_user_id` | Required, unique. 17-20 ASCII digits for a real roster. A 17-20 digit value whose digits after the first 15 are all zero is rejected as `DISCORD_ID_ROUNDED` unless its exact CSV row is explicitly overridden. `fake-...` ids are accepted only by `seed-fake`. |
| `phone` | Required, unique. 7-15 digits; only `+ - ( ) . space` punctuation. Spreadsheet scientific-notation or decimal-number forms are rejected as `PHONE_NOT_TEXT`, even when their digits would otherwise look plausible. |
| `role` | One of `Admin`, `Head`, `AH`, `Volunteer`, `FC`, `FCO` (case-insensitive; normalised). |
| `reports_to_roll_number` | Trimmed and matched case-insensitively. Empty for `Admin`, `FC` and `FCO`; optional for `Head` (if present, must be `Admin`); required for `AH` (`Head`) and `Volunteer` (`AH`). Must not be self, must exist, must be active, and must not form a cycle. |
| `verticals` | Semicolon-separated positive integer vertical ids, e.g. `1;2`. At least one is required for `Head`, `AH` and `Volunteer`; must be empty for `FC` and `FCO`; `Admin` may have zero or more. Ids must exist in `vertical` when `--db` is supplied. |
| `active` | `1` (active) or `0` (inactive). |

### Spreadsheet warning

Format the `discord_user_id` and `phone` columns as **Text** in the spreadsheet
before exporting CSV. Spreadsheet numeric cells keep only about 15 significant
digits, so a Discord id can be silently rounded, and phone numbers can be
written in scientific notation or with a decimal suffix. The loader rejects
those results with `DISCORD_ID_ROUNDED` or `PHONE_NOT_TEXT` rather than loading
corrupted identity data.

`DISCORD_ID_ROUNDED` has an explicit, audited escape hatch for a real id that
happens to end in enough zeros to look Excel-rounded: the operator passes its
CSV data row number with `--allow-rounded-discord-id`. The flag never accepts
any other malformed Discord id.

### Issue codes

| Code | Meaning |
|---|---|
| `BAD_HEADER` | The file is empty or the header is not the exact eight columns. |
| `BAD_COLUMNS` | A data row does not have exactly eight cells. |
| `EMPTY_FIELD` | `roll_number`, `name`, `phone` or `role` is blank. |
| `BAD_ROLE` | `role` is not one of the six roles. |
| `BAD_ACTIVE` | `active` is not `0` or `1`. |
| `MISSING_DISCORD` | `discord_user_id` is blank. |
| `BAD_DISCORD_ID` | Not 17-20 ASCII digits (or not a `fake-...` id under `seed-fake`). |
| `DISCORD_ID_ROUNDED` | A 17-20 digit id whose digits after the first 15 are all zero, without its row being explicitly overridden. |
| `BAD_PHONE` | Wrong digit count or an unsupported character. |
| `PHONE_NOT_TEXT` | A spreadsheet scientific-notation or decimal-number form in `phone`. |
| `BAD_VERTICAL` | A vertical token is not a positive integer, or the id does not exist in the database. |
| `VERTICAL_REQUIRED` | A `Head`, `AH` or `Volunteer` row has no vertical. |
| `VERTICAL_NOT_ALLOWED` | An `FC` or `FCO` row names a vertical. |
| `DUPLICATE_ROLL` | The roll number already appeared in the file, compared case-insensitively after trimming. |
| `DUPLICATE_PHONE` | The phone already appeared in the file. |
| `DUPLICATE_DISCORD` | The Discord id already appeared in the file. |
| `SELF_MANAGER` | A row reports to itself. |
| `UNKNOWN_MANAGER` | `reports_to_roll_number` is not another row's roll number (case-insensitive). |
| `INACTIVE_MANAGER` | `reports_to_roll_number` names a person whose `active` is `0`. |
| `ROLE_CHAIN` | A named manager's role is not allowed for the row's role under Option C. |
| `MANAGER_REQUIRED` | An `AH` or `Volunteer` row has no manager. |
| `ROLE_CANNOT_HAVE_MANAGER` | An `Admin`, `FC` or `FCO` row names a manager. |
| `REPORT_CYCLE` | The reporting edges form a cycle; every member is reported on its own line. |

The vertical existence check is skipped when `roster-check` is run without
`--db`. The form of each vertical id is still checked. This is a documented
deviation: a preview without a database cannot know which verticals exist.

## 3. `roster-check` (validation only, never writes)

```powershell
.venv\Scripts\python.exe -m backend roster-check path\to\roster.csv
.venv\Scripts\python.exe -m backend roster-check path\to\roster.csv --db D:\asec\asec.db
.venv\Scripts\python.exe -m backend roster-check path\to\roster.csv --db D:\asec\asec.db --allow-rounded-discord-id 42
```

- Exit `0`: the file is valid.
- Exit `2`: the file has issues, cannot be read, or a path is inside the
  repository.
- Output is counts only: rows, issues, roles, verticals, manager-role →
  report-role pairs, rows without a manager, maximum hierarchy depth, and one
  `row N: CODE` line per issue.
- The `role_pairs` line remains a useful preview (for example
  `Admin->Head=1`); Option C manager rules are also enforced and report
  `ROLE_CHAIN`, `MANAGER_REQUIRED`, `INACTIVE_MANAGER` or
  `ROLE_CANNOT_HAVE_MANAGER` as applicable.
- `--allow-rounded-discord-id <row[,row...]>` is repeatable. Each value is a
  comma-separated list of CSV data row numbers, each an integer at least `2`.
  A malformed flag prints usage and exits `2`. A recognised rounded id on a
  listed row is allowed and printed as `override row N: DISCORD_ID_ROUNDED`;
  it does not suppress any other issue code on that row. All other bad Discord
  ids are still rejected.
- It never creates or changes a database, even when `--db` is given, and it
  writes no override audit record.

## 4. `roster-load` (dry-run by default, writes only with `--commit`)

```powershell
# Dry-run: read-only open, validates, prints mode=dry-run loaded=0
.venv\Scripts\python.exe -m backend roster-load path\to\roster.csv --db D:\asec\asec.db

# Commit: create/migrate a missing database, validate, then load in one transaction
.venv\Scripts\python.exe -m backend roster-load path\to\roster.csv --db D:\asec\asec.db --commit

# Commit with an explicit per-row rounded-ID override
.venv\Scripts\python.exe -m backend roster-load path\to\roster.csv --db D:\asec\asec.db --commit --allow-rounded-discord-id 42
```

- Without `--commit`, the database is opened read-only. A missing database is
  refused rather than created.
- With `--commit`, a missing database is created and migrated first. The
  validation still runs before any person is written, and the whole insert is
  one transaction.
- A non-empty `person` table is refused. Loading the same file twice is
  therefore refused by the same rule.
- `--allow-rounded-discord-id` works the same way as in `roster-check` (and may
  also be repeated). A dry run validates and prints the override line but
  writes nothing. Only a successful `--commit` inserts a
  `roster_override_audit` row (CSV row number, `DISCORD_ID_ROUNDED`,
  `--allow-rounded-discord-id`, timestamp) inside the same transaction. The
  audit row contains no roster value; if the load rolls back, no audit row is
  kept.
- Migration `0036` adds the case-insensitive unique index on
  `person.roll_number` and the `roster_override_audit` table. Roll spelling
  remains trimmed with original case preserved.
- Exit `0`: dry-run valid, or committed with `loaded=N`.
- Exit `2`: validation failed, the database rejected the load, a path was
  inside the repository, or the file could not be read.

## 5. `roster-correct` (dry-run by default, writes only with `--commit`)

This is the narrow approved correction path for a wrong Discord id already
attached to a loaded person. It does not edit names, phones, roles, managers,
verticals, roll numbers or active flags, and it creates no roster API.

```powershell
# Dry-run: read-only, reports pending migrations, validates and prints counts
.venv\Scripts\python.exe -m backend roster-correct `
  --db D:\asec\asec.db `
  --roll-number <roll> `
  --discord-user-id <new id> `
  --reason "<short operator reason>"

# Commit: refuses pending migrations; update + audit + revoke in one transaction
.venv\Scripts\python.exe -m backend roster-correct `
  --db D:\asec\asec.db `
  --roll-number <roll> `
  --discord-user-id <new id> `
  --reason "<short operator reason>" `
  --commit

# Commit a genuinely zero-tailed id that looks spreadsheet-rounded
.venv\Scripts\python.exe -m backend roster-correct `
  --db D:\asec\asec.db `
  --roll-number <roll> `
  --discord-user-id <new id> `
  --reason "<short operator reason>" `
  --allow-rounded-discord-id `
  --commit
```

### Rules

- The database path must be outside the repository. The target roll number is
  trimmed and matched case-insensitively and must match exactly one active or
  inactive person; unknown or ambiguous matches are refused before any write.
- The new Discord id is trimmed and must be 17-20 ASCII digits with no leading
  zero. It must not belong to any other person and must differ from the
  person's current id. Fake `fake-...` ids are never accepted here.
- A 17-20 digit value whose digits after the first 15 are all zero is refused
  as `DISCORD_ID_ROUNDED` unless `--allow-rounded-discord-id` is passed. The
  override is recorded in the audit row as `override_flag` and printed as
  `override=DISCORD_ID_ROUNDED`; it never hides any other validation failure.
- Without `--commit`, the database is opened read-only and nothing is written.
  Any pending migrations are reported as `pending migrations:` followed by
  `version: name` lines without applying them; the dry-run line then reports
  what would change:
  `mode=dry-run category=UPDATE_DISCORD_USER_ID updated=0 would_update=1 sessions_to_revoke=N challenges_to_consume=M`.
- `--commit` never runs migrations. It checks pending migrations read-only
  first; if any are pending it refuses with exit `2`, lists them and instructs
  the operator to take a backup and run the explicit
  `python -m backend migrate --db <database path> --backup-dir <backup directory>`
  command. Nothing is written in that case.
- Only when no migrations are pending does `--commit` run one SQLite
  transaction:
  1. updates only `person.discord_user_id` for that one person;
  2. inserts one `person_correction` row with `old_discord_user_id_masked`,
     `old_discord_user_id_hash`, `new_discord_user_id_masked`,
     `new_discord_user_id_hash`, trimmed `reason`, canonical UTC `corrected_at`,
     `actor = 'cli'` and the optional `override_flag`;
  3. sets `revoked_at` to the same `corrected_at` on that person's sessions
     that were not revoked, and `consumed_at` on that person's pending OTP
     challenges.
  If any step fails, the transaction rolls back and nothing is written.
- Audit values use fixed placeholders (`[DISCORD_ID]` or `[NO_DISCORD_ID]` for
  a missing old id) and 64-character lowercase SHA-256 hashes. Raw old/new ids
  and the raw roll number never appear in the audit row or in CLI output.
- After commit, existing sessions for that person are invalid and old pending
  OTP challenges cannot complete. The next sign-in request sends its code to
  the new Discord id; the old id is no longer attached to the person.
- Commit output is counts/codes only:
  `mode=committed category=UPDATE_DISCORD_USER_ID updated=1 sessions_revoked=N challenges_consumed=M`.
- Exit `0`: dry-run valid, or committed with `updated=1`.
- Exit `2`: invalid/malformed arguments, rejected validation code, pending
  migrations on `--commit`, database or migration-state failure, or a path
  inside the repository. Failure lines are `roster-correct failed: <CODE>` or a
  sanitised database message and never include roster values or the reason.

### Validation codes

| Code | Meaning |
|---|---|
| `BAD_DISCORD_ID` | New id is blank, has a leading zero, or is not 17-20 ASCII digits. |
| `DISCORD_ID_ROUNDED` | New id is a 17-20 digit zero-tailed value without `--allow-rounded-discord-id`. |
| `DUPLICATE_DISCORD` | New id already belongs to another person. |
| `SAME_DISCORD_ID` | New id equals the person's current id. |
| `UNKNOWN_ROLL_NUMBER` | No active or inactive person matches the trimmed, case-insensitive roll number. |
| `AMBIGUOUS_ROLL_NUMBER` | More than one person matches the trimmed, case-insensitive roll number. |
| `INVALID_REASON` | Reason is blank after trimming. |
| `INVALID_ACTOR` | Internal actor value is blank; not reachable from the CLI. |
| `INVALID_TIMESTAMP` | Internal clock value is not timezone-aware ISO-8601. |

### Migration `0037`

`backend/db/migrations/0037_person_correction.sql` adds the
`person_correction` table, its constraints (fixed masked placeholders, 64-hex
hashes, non-blank reason/corrected_at/actor, optional fixed override flag),
an index on `(person_id, corrected_at, id)` and append-only triggers
`person_correction_no_update` / `person_correction_no_delete` that abort any
`UPDATE` or `DELETE` with `person_correction_append_only`.

## 6. `vertical-load` (dry-run by default, writes only with `--commit`)

`roster-load` refuses a vertical id that does not exist, so the real verticals
must be created first. No migration seeds them and `import-groups` only
references existing verticals; this is the owner-run seeding step. It never
edits or deletes a vertical.

The CSV has exactly two columns (UTF-8, optional BOM):

```text
id,name
```

```powershell
# Dry-run: read-only open, validates, prints mode=dry-run loaded=0
.venv\Scripts\python.exe -m backend vertical-load path\to\verticals.csv --db D:\asec\asec.db

# Commit: create/migrate a missing database, validate, then insert in one transaction
.venv\Scripts\python.exe -m backend vertical-load path\to\verticals.csv --db D:\asec\asec.db --commit
```

| Code | Meaning |
|---|---|
| `BAD_HEADER` | The file is empty or the header is not exactly `id,name`. |
| `BAD_COLUMNS` | A data row does not have exactly two cells. |
| `BAD_ID` | `id` is not a positive ASCII integer that fits a SQLite INTEGER. |
| `EMPTY_NAME` | `name` is blank. |
| `DUPLICATE_ID` | The id already appeared in the file (after normalisation). |
| `DUPLICATE_NAME` | The name already appeared in the file. |
| `EXISTING_ID` | The id already exists in the database. |
| `EXISTING_NAME` | The name already exists in the database. |

- Messages contain a CSV row number and an issue code only; no id or name is
  printed, so a failed run is safe to paste into an issue.
- Without `--commit`, the database is opened read-only and a missing database is
  refused. With `--commit`, a missing database is created and migrated first,
  and the whole insert is one transaction.
- Names are stored trimmed. Ids are stored as positive integers, so `1` and `01`
  are the same id.
- Exit `0`: dry-run valid, or committed with `loaded=N`.
- Exit `2`: validation failed, the database rejected the load, a path was inside
  the repository, or the file could not be read.

## 7. Fake development roster and local sign-in

`seed-fake` builds a temporary database with an obviously fake roster so the
Android app can sign in against the real API during development. It uses the
same parser, validator and insert path as a real load, with `allow_fake_ids`
enabled, and its generated roster satisfies the six-role Option C rules.

```powershell
# Default 12 people; minimum 7. The path must be outside the repository.
.venv\Scripts\python.exe -m backend seed-fake --db C:\Users\me\asec-dev\seed.db

# Start the API with the console OTP sender
$env:ASEC_DB_PATH = "C:\Users\me\asec-dev\seed.db"
.venv\Scripts\python.exe -m backend serve-api --dev-otp
```

- `seed-fake` refuses an existing database, a path inside the repository, an
  impossible people count, and `ASEC_PRODUCTION` set.
- It prints `Admin: ...`, `Head: ...`, `AH: ...`, `Volunteer: ...`, the empty
  `FC`/`FCO` counts and `Inactive: ...` roll numbers so a developer can pick
  one. These are fake roll numbers, intentionally printed.
- `serve-api --dev-otp` refuses to start in production (`ASEC_PRODUCTION`) and
  refuses a database containing any Discord id without the `fake-` prefix.
- The sender prints `roll number -> code` to the server console only. The code
  is never returned in the HTTP response, stored in a response, or logged by
  the auth service.
- Without `--dev-otp`, `serve-api` keeps the existing behaviour: it records
  `SENDER_UNCONFIGURED` when no sender is configured.

## 8. Assumptions and open questions for the owner

These are recorded rather than silently resolved:

1. **Option C role chain is implemented.** The SRS states that a volunteer
   reports to an AH and an AH to a Head but does not fully define a Head's
   manager or the rules for Admin, FC and FCO. The approved Option C decision
   resolves this: Volunteer → AH, AH → Head, Head → an Admin or no manager;
   Admin, FC and FCO have no manager. Head, AH and Volunteer need at least one
   vertical; FC and FCO need none. The loader enforces this and reports the
   codes listed in §2.
2. **One load per database, plus narrow Discord-id correction.** The SRS does
   not describe a general incremental roster update command. A roster change
   before the festival still means a fresh database and a fresh load; the only
   post-load mutation is `roster-correct`, which changes one person's Discord
   id and revokes that person's sessions/challenges with an append-only audit
   record.
3. **Phone format.** The SRS does not fix a country or format, so the loader
   checks 7-15 digits and a punctuation allow-list only, while rejecting
   spreadsheet scientific/decimal forms.
4. **Vertical seeding.** `vertical-load` creates the real verticals from an
   `id,name` CSV before `roster-load`. The owner still supplies and reviews the
   real vertical list; the command does not invent or edit one.

## 9. Verification

The slice is covered by `tests/test_roster.py` (validation codes including
Option C chain/vertical rules, roll trimming and case-insensitive uniqueness
and manager matching, rounded-Discord rejection/override/audit, phone
text-form rejection, dry-run vs commit, rollback, role-pair preview, seed
determinism, production and fake-roster refusals, OTP console output,
visibility after a seeded load), `tests/test_migrations_roster_case.py`
(migration 0036 NOCASE unique index and override audit schema),
`tests/test_roster_correct.py` (dry-run no writes, pending-migration reporting
without applying, commit refusal of pending migrations with backup/migrate
guidance, commit updates only the Discord id, masked+hashed append-only audit,
duplicate/same-id/unknown/ambiguous rejection, rounded-id override,
case-insensitive roll lookup, inactive person, session revocation, pending
challenge consumption, corrected sign-in to the new id and refusal of the old
session/id, repository path refusal),
`tests/test_migrations_person_correction.py` (migration 0037 schema
constraints and append-only update/delete triggers),
`tests/test_api_auth_signin_case.py` and `tests/test_auth.py` (trimmed and
case-insensitive sign-in, shared case-variant rate limiting, neutral unknown
roll response), `tests/test_vertical_import.py` (vertical validation codes,
dry-run vs commit, rollback, repository boundary, re-run refusal) and by the
`--dev-otp` usage test in `tests/test_api_cli.py`. Mutation checks and exact
command outcomes are recorded in `docs/PHASE12_PROGRESS.md`.
