# Database, roster and recovery

Each festival edition owns an independent SQLite database. The backend applies forward-only, checksummed migrations. Keep the deployment profile, backups and real roster data outside Git.

## Select and inspect the database

Use the exact values from the selected edition's profile. `db-status` prints the resolved database path even when the selected database has pending migrations.

```powershell
Set-Location D:\ASEC
$python = 'D:\ASEC\.venv\Scripts\python.exe'
$edition = 'my-fest-2027'
$deploymentRoot = "D:\ASEC-Local\deployments\$edition"
$profile = Join-Path $deploymentRoot 'deployment.toml'
$status = & $python -m backend --profile $profile db-status
$status
$db = ($status | Select-String '^database=' | Select-Object -First 1).Line.Substring(9)
$backupDir = & $python -c 'import sys, tomllib; from pathlib import Path; p=Path(sys.argv[1]); print((p.parent / tomllib.loads(p.read_text(encoding="utf-8"))["database"]["backup_directory"]).resolve())' $profile
```

Verify the printed edition ID, environment, provenance and profile match before continuing. For testing, set `$deploymentRoot = 'D:\ASEC-Local\testing'` and use its profile.

## Import verticals and the roster

Place the reviewed CSVs under the external edition directory. The vertical CSV header is `id,name`. The roster CSV header is `roll_number,name,discord_user_id,phone,role,reports_to_roll_number,verticals,active`. Keep roll numbers, phone numbers and Discord IDs as text. An optional Discord ID or phone can be blank where allowed by the roster and onboarding rules.

| Role | Membership and reporting |
|---|---|
| Admin, FC, FCO | Use the exact role token. Leave `verticals` and `reports_to_roll_number` blank. |
| Head | Use `Head` and list the vertical ID or IDs. Leave the manager blank. |
| AH | Use `AH` and list the relevant verticals and their Heads' roll numbers in matching order. |
| Volunteer | Use `Volunteer` and point each membership to its actual AH. An authorized AH can also add volunteers through My team. |

The delimiter within a CSV field for multiple vertical IDs and per-vertical managers is a semicolon. Keep the same order in both fields. Use `1` or `0` for `active`. A manager participating in all listed verticals can be named once. Review any validation errors before writing data.

```powershell
$verticalCsv = Join-Path $deploymentRoot 'roster\verticals.csv'
$rosterCsv = Join-Path $deploymentRoot 'roster\roster.csv'

& $python -m backend vertical-load $verticalCsv --db $db
& $python -m backend vertical-load $verticalCsv --db $db --commit
& $python -m backend roster-check $rosterCsv --db $db
& $python -m backend roster-load $rosterCsv --db $db --commit
```

Without `--commit`, `vertical-load` validates the file and reports potential writes. Roster load is a one-time seed for a fresh database. Use audited membership and identity correction commands for later changes.

## Backup, validation and export

```powershell
& $python -m backend --profile $profile db-status
& $python -m backend --profile $profile backup --dry-run
& $python -m backend --profile $profile backup

$exportDir = Join-Path $deploymentRoot ('exports\masked-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
& $python -m backend export --db $db --destination $exportDir
```

`backup` validates the SQLite copy against the source and writes a manifest in the backup directory. Preserve the manifest, backup and its verified path. Offline independent validation can open the backup read-only and run the checks below. Point `$backupFile` to the exact verified file printed by the CLI.

```powershell
$backupFile = Read-Host 'Enter the full verified backup file path'
& $python -c 'import sqlite3, sys; from pathlib import Path; c=sqlite3.connect(Path(sys.argv[1]).resolve().as_uri()+"?mode=ro", uri=True); integrity=c.execute("PRAGMA integrity_check").fetchall(); fk=c.execute("PRAGMA foreign_key_check").fetchall(); print("integrity:", integrity, "foreign key violations:", len(fk)); sys.exit(integrity != [("ok",)] or bool(fk))' $backupFile
```

Exports are masked by default and serve review and audit. Keep them protected and use the SQLite backup for restoration.

## Upgrade a database with legacy festival tasks

1. Stop API, delivery, scheduled maintenance and other database users. Resolve the active `$profile`, `$db` and `$backupDir` as above.
2. Record the edition identity and preserve a verified backup. Managed `backup` requires a current schema. For this pending-schema upgrade, `migrate` automatically writes and verifies a SQLite backup before applying any migration. For an additional independent pre-upgrade copy, use the legacy backup command with the server stopped and the database explicitly selected.

```powershell
$previousAsecDb = $env:ASEC_DB_PATH
try {
    $env:ASEC_DB_PATH = $db
    & $python -m backend backup --dest $backupDir
    if ($LASTEXITCODE -ne 0) { throw 'Pre-upgrade backup failed.' }
} finally {
    $env:ASEC_DB_PATH = $previousAsecDb
}
```

3. Validate the backup file using the read-only check above. Inspect pending migrations and apply them.

```powershell
& $python -m backend migrate --db $db --backup-dir $backupDir --dry-run
& $python -m backend migrate --db $db --backup-dir $backupDir
& $python -m backend migrate --db $db --backup-dir $backupDir --dry-run
```

4. Verify task and assignment counts, creators, recipients, dates, status, cancellation history and notification event references. Read the backup and upgraded database through read-only SQLite connections. Migration 0053 allocates festival task IDs above the maximum pre-upgrade canonical task ID. Locate migrated rows through `task.legacy_festival_task_id` and compare the backup's `festival_task` and `festival_task_history` records with `task`, `task_assignee` and `task_history`. Existing vertical IDs stay stable, and compatibility links retain the original festival task IDs. Repeat the integrity and foreign-key check against `$db`.
5. Run `db-status` and `doctor`, restart API and delivery from the same profile, and rehearse sign-in, incoming work, editing, delegation and notification navigation.

```powershell
& $python -m backend --profile $profile db-status
& $python -m backend --profile $profile doctor
```

The upgrade runs in one migration transaction and checks foreign keys before committing. Retain the pre-upgrade backup and the failed database separately if verification fails.

## Managed import and recovery

Stop database users. Import a verified managed backup to a fresh path inside the intended edition's data directory.

```powershell
$newDatabasePath = Join-Path $deploymentRoot ('data\recovered-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.db')
& $python -m backend --profile $profile db-import --from $backupFile --to $newDatabasePath
```

The import validates the source edition and environment, creates a fresh instance identity, revokes old sessions, deactivates push endpoints and pauses delivery. Validate the imported copy with the read-only check. Keep the original database and update only `[database].path` in the selected profile after verification. Run `db-status` and `doctor` on that profile, start the API, and rehearse a fresh sign-in. Delivery requires an explicit Admin resume after the restored data and recipient state are reviewed. See [Operations](OPERATIONS.md).

Unidentified legacy backups use the guarded offline `restore` command to create a new copy. Adoption of an unidentified standalone database is production/staging owner work with a verified backup and `db-init --adopt-legacy`. Use `db-import` for managed backups. Synthetic reset and roster reload are covered in [Testing](TESTING.md).

The SRS DR-07 retention procedure also covers exports, backups and off-host copies. Keep cleanup disabled until its documented prerequisites are satisfied.
