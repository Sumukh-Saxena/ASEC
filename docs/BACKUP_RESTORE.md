# SQLite backup and restore

S10 provides local, operator-run backup and recovery commands. The repository also ships Linux systemd units (`deploy/linux/asec-backup.service` and `asec-backup.timer`) that can schedule the local backup command every 15 minutes with `--keep 14`. These are operational safeguards, not off-host replication or a complete disaster-recovery system. They support data integrity requirements DR-01 and the backup-retention concern in DR-07; they do not perform DR-07 deletion (the fail-closed `backend cleanup` command is described in [KNOWN_GAPS.md](KNOWN_GAPS.md)).

## Backup

Configure `ASEC_DB_PATH` to the existing SQLite database, then run:

```powershell
python -m backend backup --dest D:\ASEC-backups
python -m backend backup --dest D:\ASEC-backups --keep 14
python -m backend backup --dest D:\ASEC-backups --keep 14 --dry-run
```

The command uses SQLite's online backup API, so committed WAL content is included and concurrent database writes can continue. Each copy is checked with `PRAGMA integrity_check` and table row counts from the source snapshot before publication. It is written to a timestamped `asec-backup-*.sqlite3` file, then published atomically without replacing an existing file. Runs targeting one directory serialize manifest and retention updates, using an OS file lock on Windows and POSIX. The destination must resolve outside the repository. The live database is never modified by backup.

Pruning is disabled unless `--keep N` is supplied (`N` must be positive). The ownership manifest records only verified, published copies. A candidate must match the strict filename pattern and appear exactly once in a valid manifest. If the manifest is missing, malformed, or differs from the matching files on disk, backup/pruning stops rather than guessing. `--dry-run` lists files that retention would prune and does not create a backup or delete anything.

The manifest is replaced atomically after publishing a verified file. A process interruption between those operations can leave an unrecorded file; later commands detect the mismatch and refuse pruning. Keep the backup file and resolve the manifest mismatch manually before resuming retention. A hard process interruption can also leave a hidden temporary file; it is never published or pruned automatically. After confirming no backup/restore command is running, an operator may inspect and remove only that command's stale temporary artifact. Backups should be copied to a separately protected location; the backup command and local systemd timer do not transfer them off-host.

## Restore

```powershell
python -m backend restore --from D:\ASEC-backups\asec-backup-<timestamp>-<id>.sqlite3 --to D:\ASEC-data\asec-restored.sqlite3
```

The source and temporary restored copy are verified before publication. Restore refuses an existing target and uses an atomic no-overwrite publication, including if another process creates the target during restore. A failed restore removes only its own unpublished temporary copy and does not touch an existing target. It prints manual swap instructions; it never changes `ASEC_DB_PATH` or replaces the live database.

## Migrations

Before a real migration, stop the API, `run-live`, `deliver`, and every other process using the database. The migration command is an offline maintenance operation; it does not coordinate or stop those processes.

```powershell
python -m backend migrate --db D:\ASEC-data\asec.sqlite3 --backup-dir D:\ASEC-backups --dry-run
python -m backend migrate --db D:\ASEC-data\asec.sqlite3 --backup-dir D:\ASEC-backups
```

Dry-run lists pending, checksum-validated migrations using read-only database access. It does not create migration tracking tables, backups, or other database changes. A real run first publishes and verifies a backup; only then does it invoke the existing forward-only migration runner. If backup fails, migrations do not start. If a migration fails, the backup is retained and its path is reported; the command never restores over the live database. Some migration groups are transactional, but earlier successful migration transactions may already be committed when a later migration fails. Keep services stopped and recover deliberately from the verified backup to a new path if needed.

## Owner restore drill

Run this drill before relying on a backup operationally, and repeat it after changing storage or deployment procedures:

1. Create a backup with `python -m backend backup --dest <backup-dir>` and record the printed path.
2. Restore it to a new, empty path with `python -m backend restore --from <backup> --to <new-path>`.
3. Confirm the restore reports success and that the application can open the restored database with the expected schema and representative records.
4. In a planned maintenance window, stop all database users, temporarily point the service configuration to the restored path, start the service, and verify the relevant workflows.
5. Stop the service and restore the original path configuration. Keep both original and restored files until the owner confirms the drill succeeded.

Do not perform the drill by replacing the live database. Choose a backup destination outside the repository and outside any cloud-synced directory. The repository's Linux backup timer configures only a local schedule; it does not configure off-host replication, encryption at rest, or automated restore rollback.
