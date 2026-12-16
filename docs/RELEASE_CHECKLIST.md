# ASEC release checklist

**This document is a checklist, not evidence that a release is ready. Owner-run
items start `PENDING`.** Record the date (UTC), responsible person and
redacted evidence for every item before marking it `PASS`. Any `FAIL` or
`PENDING` item means release sign-off is not complete. Never put credentials,
bot tokens, signing passwords, service-account JSON, raw roster values or raw
Discord ids in this file, command output pasted into tickets, or commit
history.

See also `docs/FREEZE_CHECKLIST.md` (release-freeze checks),
`docs/RELEASE.md` (Android build/signing), `docs/RUNBOOK.md` (service
operations), `docs/BACKUP_RESTORE.md` (backup/restore) and `docs/ROSTER.md`
(roster rules and commands).

Release candidate commit: ____________________  Version name/code: ____________________

| # | Release check | Status (PASS / FAIL / PENDING) | Date (UTC) | Responsible person | Evidence / notes |
| --- | --- | --- | --- | --- | --- |
| 1 | Approved release candidate is built from the intended commit and the agreed backend test, type, lint and OpenAPI checks are green. Record the commands and actual outcomes in the release record. | PENDING |  |  |  |
| 2 | Owner-controlled release signing key is backed up and the signed APK passes signature/version/manifest verification per `docs/RELEASE.md` and `docs/FREEZE_CHECKLIST.md`. | PENDING |  |  |  |
| 3 | Production configuration is reviewed outside the repository; no secret value is printed, copied into the checklist, or committed. | PENDING |  |  |  |
| 4 | Production database backup/restore procedure has been drilled per `docs/BACKUP_RESTORE.md`; a verified pre-release backup location and restore owner are recorded. | PENDING |  |  |  |
| 5 | If this release changes the schema, every real database receives a verified backup **before** any migration runs (see §1). | PENDING |  |  |  |
| 6 | Roster CSV is prepared with the required text columns, validated, and loaded once into a fresh migrated database after verticals exist (see §2). | PENDING |  |  |  |
| 7 | Any production Discord-id correction after roster load follows the `roster-correct` runbook (see §3) with its audit and session/challenge revocation verified. | PENDING |  |  |  |
| 8 | Post-deploy verification on the deployed build passes `/readyz`, sign-in smoke, background worker/delivery heartbeats and owner sign-off. | PENDING |  |  |  |

## 1. Backup before every real migration

Migrations are forward-only and are an offline maintenance operation. Never
run a migration against a real database without a verified backup first, and
never treat a failed migration as permission for an automatic restore over the
live file.

1. Announce the maintenance window if services must stop. Stop the API,
   `run-live`, `deliver` and every other process using the database.
2. Run a backup from configuration that points at the real database path
   (`ASEC_DB_PATH`), with the destination outside the repository:
   ```powershell
   python -m backend backup --dest D:\ASEC-backups
   ```
3. Record the printed verified backup path outside the repository. Confirm the
   backup is readable and retained before continuing.
4. Review pending migrations, then apply them with the verified backup step
   built into the migration command:
   ```powershell
   python -m backend migrate --db D:\ASEC-data\asec.sqlite3 --backup-dir D:\ASEC-backups --dry-run
   python -m backend migrate --db D:\ASEC-data\asec.sqlite3 --backup-dir D:\ASEC-backups
   ```
5. If migration fails, keep services stopped and retain the printed backup.
   Recover deliberately to a new path with `python -m backend restore --from
   <verified-backup> --to <new-path>` and verify it before changing
   configuration, per `docs/BACKUP_RESTORE.md`.
6. Start the API, worker and delivery services again in the documented order
   and verify readiness.

## 2. Roster preparation, validation and load

There is no roster API. Keep the CSV and database outside the repository and
never commit real roster data.

1. In the spreadsheet, format **`discord_user_id` and `phone` columns as Text**
   before exporting CSV. Numeric spreadsheet cells keep only about 15
   significant digits and can silently round Discord ids or turn phone numbers
   into scientific notation or decimals.
2. Export UTF-8 CSV with this exact header:
   `roll_number,name,discord_user_id,phone,role,reports_to_roll_number,verticals,active`.
3. Record the exact **CSV data row numbers** (header is row 1; first data row is
   2) only for genuine Discord ids that look spreadsheet-rounded (17-20 digits
   with all-zero digits after the first 15). Verify each such raw id against
   the source. Do not use an override for any other malformed id.
4. Seed verticals first if needed, then validate without writing:
   ```powershell
   python -m backend roster-check path\to\roster.csv --db D:\ASEC-data\asec.sqlite3
   python -m backend roster-check path\to\roster.csv --db D:\ASEC-data\asec.sqlite3 --allow-rounded-discord-id 42,57
   ```
   The validator prints only row numbers and issue codes. Fix every reported
   row/code before loading; a rounded id without an override reports
   `DISCORD_ID_ROUNDED`.
5. Dry-run the load, then commit into a fresh database (a non-empty `person`
   table is refused):
   ```powershell
   python -m backend roster-load path\to\roster.csv --db D:\ASEC-data\asec.sqlite3
   python -m backend roster-load path\to\roster.csv --db D:\ASEC-data\asec.sqlite3 --commit --allow-rounded-discord-id 42,57
   ```
   Only `--commit` writes people and `roster_override_audit` rows, in one
   transaction. Omit `--allow-rounded-discord-id` when there are no verified
   rounded rows.
6. Confirm the load printed `mode=committed loaded=N` and verify sign-in using
   the roster's expected Discord destination before the event. Do not paste raw
   roll numbers or Discord ids into shared logs.

## 3. `roster-correct` runbook (wrong Discord id on a loaded person)

Use only for a wrong Discord id already attached to a person. It does not
change roles, managers, verticals, phones, roll numbers or active flags, and
it never edits or deletes audit history. The command is dry-run by default;
its output is counts and codes only, never the roll number, Discord id or
reason. Shell history/terminal capture still contains the command arguments,
so use an approved operator shell and do not paste them into shared tickets.

1. Create and verify a fresh backup before any real migration, and before this
   production change in line with change control:
   ```powershell
   python -m backend backup --dest D:\ASEC-backups
   ```
   The database path must be outside the repository. `roster-correct` never
   runs migrations. If migrations are pending, `--commit` refuses with a
   non-zero exit code, writes nothing and tells you to migrate explicitly.
2. Run a dry run to check migration state and confirm the target matches
   exactly one active or inactive person and see the revocation counts:
   ```powershell
   python -m backend roster-correct `
     --db D:\ASEC-data\asec.sqlite3 `
     --roll-number "<roll number>" `
     --discord-user-id "<verified new id>" `
     --reason "<short operator reason>"
   ```
   If the output reports `pending migrations:` followed by `version: name`
   lines, the dry run applied nothing; stop and follow §1 to take a verified
   backup and run the explicit migration command before continuing:
   ```powershell
   python -m backend migrate --db D:\ASEC-data\asec.sqlite3 --backup-dir D:\ASEC-backups --dry-run
   python -m backend migrate --db D:\ASEC-data\asec.sqlite3 --backup-dir D:\ASEC-backups
   ```
   Re-run the `roster-correct` dry run after migrations are current. Expected
   success line:
   `mode=dry-run category=UPDATE_DISCORD_USER_ID updated=0 would_update=1 sessions_to_revoke=N challenges_to_consume=M`.
   Nothing is written by the dry run. Refusals print
   `roster-correct failed: <CODE>` and exit `2`
   (`UNKNOWN_ROLL_NUMBER`, `AMBIGUOUS_ROLL_NUMBER`, `BAD_DISCORD_ID`,
   `DISCORD_ID_ROUNDED`, `DUPLICATE_DISCORD`, `SAME_DISCORD_ID`,
   `INVALID_REASON`). Do not retry with a different person or bypass a code.
3. If, and only if, the new id was independently verified as a genuine
   zero-tailed id, add `--allow-rounded-discord-id`. The dry run prints
   `override=DISCORD_ID_ROUNDED`; this override never accepts any other bad id.
4. Commit the correction:
   ```powershell
   python -m backend roster-correct `
     --db D:\ASEC-data\asec.sqlite3 `
     --roll-number "<roll number>" `
     --discord-user-id "<verified new id>" `
     --reason "<short operator reason>" `
     --commit
   ```
   Add `--allow-rounded-discord-id` only in the verified override case. Confirm
   `mode=committed category=UPDATE_DISCORD_USER_ID updated=1
   sessions_revoked=N challenges_consumed=M`. If migrations are still pending,
   `--commit` refuses with exit `2`, writes nothing and repeats the backup plus
   explicit `python -m backend migrate --db ... --backup-dir ...` instruction;
   complete that migration path first and retry.
5. In one transaction this updated only `person.discord_user_id`, appended one
   `person_correction` row with masked placeholders and SHA-256 hashes of the
   old/new ids (never raw ids), and revoked that person's active sessions and
   pending OTP challenges. Do not edit `person_correction` directly; SQLite
   triggers reject `UPDATE` and `DELETE` with
   `person_correction_append_only`.
6. Verify the person can request a sign-in code and that it is sent to the new
   Discord id, old sessions are rejected, and the old id no longer signs them
   in. If a second change is needed, repeat the runbook from step 1 so a new
   audit row records it. Never edit or delete old audit rows. If data recovery
   is required, use the backup/restore runbook instead of direct SQL edits.

## 4. Owner sign-off

Record any remaining `PENDING` or `FAIL` item openly. Release is approved only
when every applicable checklist row and release-freeze item is `PASS` with
date, responsible person and redacted evidence, and the release owner records
the final release version, backup location and rollback owner.
