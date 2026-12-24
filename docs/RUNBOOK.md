# ASEC operations runbook

This runbook covers the Sprint 2 Linux and Windows service deployment. It is not a substitute for the reviewed production configuration or the backup/restore procedures in [BACKUP_RESTORE.md](BACKUP_RESTORE.md).

## Startup order and readiness

Before first startup, install the reviewed application build and dependencies, create the production environment file from `deploy/asec.env.example`, configure the current privacy notice and stable S8 HMAC key, and apply migrations offline using the backup procedure below. Use a dedicated `asec` Linux account or a dedicated Windows service account. On Linux, provision `/var/lib/asec` and `/var/backups/asec` owned by `asec:asec` with mode `0750` (the systemd units also declare `StateDirectory=asec` and use `UMask=0077`); place `/etc/asec/asec.env` under root control (mode `0600` or `0640` with group `asec`). Provision `/etc/asec/firebase-service-account.json` as root-owned mode `0600`: `LoadCredential` gives the delivery unit a private runtime copy, and its wrapper exports the JSON only into the child process environment without printing it. Keep the database and backup directories on monitored, writable storage.

Start the API first, then the live worker, then delivery. If the backend uses a self-hosted model service, start `asec-model.service` before or alongside the worker; the worker retries model failures through its existing retry policy, so ordering between them is not a hard startup dependency. Linux: `systemctl start asec-api`, `systemctl start asec-worker`, `systemctl start asec-deliver`, and where used `systemctl start asec-model`. Windows: start `ASEC-serve-api`, `ASEC-run-live`, then `ASEC-deliver` in Task Scheduler; run the model service separately or point the backend at an external model service. Enable both `READYZ_EXPECT_WORKER` and `READYZ_EXPECT_DELIVERY` for every deployment that expects those processes; their defaults are false. Verify the externally served `/readyz` returns ready after the worker and delivery heartbeats are current. Configure Caddy's `api.example.org` example to the actual DNS name; set `API_TRUSTED_PROXY_CIDRS` only to the exact address ranges from which the API receives proxy connections (for a loopback Caddy-to-API connection, normally the relevant `127.0.0.1/32` and/or `::1/128`). The default trusted proxy list is empty. The proxy must replace client-supplied forwarding headers at the edge.

The repository's `deploy/Caddyfile.example` sets `Strict-Transport-Security: max-age=31536000` on the HTTPS site because the API itself does not emit HSTS (NFR-SEC-06). Verify the header on a real HTTPS response from the configured hostname. Install `asec-backup.service` and its `asec-backup.timer` (every 15 minutes, local `--keep 14`) and enable the timer so local verified backups run automatically. Keep `asec-cleanup.timer` disabled: `python -m backend cleanup` is fail-closed and reports `off_host_cleanup_unimplemented` without deleting data; DR-07 retention/deletion remains a manual Admin responsibility until off-host deletion is implemented and validated.

## Restart and component recovery

Each systemd unit uses `Restart=on-failure`; Windows scheduled tasks retry up to ten times at one-minute intervals. The registration script prompts for the dedicated Windows service-account password and Task Scheduler stores its logon credential; the account must have logon-as-batch rights and read access to the protected environment file and install. Inspect service/task state and sanitized application logs without printing environment values, FCM JSON, authentication material, or request credentials.

- API: check `/readyz`, database availability, and migration state; correct the cause, then restart only the API (`systemctl restart asec-api` or restart `ASEC-serve-api`).
- Worker: check `READYZ_EXPECT_WORKER`, heartbeat age, database access, and worker logs; restart `asec-worker` / `ASEC-run-live` after fixing the cause.
- Delivery: check `READYZ_EXPECT_DELIVERY`, FCM configuration presence, heartbeat age, and delivery logs; restart `asec-deliver` / `ASEC-deliver` after fixing the cause. Never display the service-account JSON while diagnosing. A `SENDING` row carries a `claimed_at` lease (`NOTIFICATION_CLAIM_LEASE_SECONDS`, default 300 s); recovery only requeues stale claims and a late worker cannot overwrite a new claim. Delivery remains at-least-once and the `deliver` process lock must not be bypassed.
- Model service (when used): check `systemctl status asec-model.service`, `curl -fsS http://127.0.0.1:9000/healthz`, and `journalctl -u asec-model.service -n 50 --no-pager`. `/healthz` reports only that the HTTP service is up and does not call Ollama; inspect the backend worker logs for model-call failures, verify `AI_BASE_URL`, `AI_MODEL_ID`, `AI_PROMPT_VERSION` and `AI_API_KEY` match the model service settings, and restart `asec-model` after changing prompt files, environment settings or the Ollama model behind an unchanged tag. Never print `MODEL_SERVICE_API_KEY`, `AI_API_KEY` or other environment values. See [MODEL_SERVICE.md](MODEL_SERVICE.md).
- Proxy: validate the Caddy configuration and certificate/network status, then reload Caddy. Confirm that the API sees only the configured trusted proxy peer, that `/readyz` remains available over HTTPS, and that HTTPS responses carry the expected HSTS header.

Do not suppress a non-ready response merely to make monitoring green. `/readyz` reason codes are fixed and intentionally omit paths, secrets, SQLite exception messages, and diagnostic details; investigate using restricted host/service logs and a known-good operational checklist.

## Upgrade: backup, migrate, restart

Schedule an offline maintenance window. Announce downtime and confirm an operator can restore the last verified backup. Stop all API, worker, delivery, and other processes using the database. Create and verify a backup with `python -m backend backup --dest <backup-directory>`. Run `python -m backend migrate --db <database-path> --backup-dir <backup-directory> --dry-run`; review the planned migrations. Then run the same command without `--dry-run`. A real migration refuses to begin unless it has published a verified backup. If migration fails, retain that backup and inspect the failure; the command never restores automatically or overwrites the live database.

Install the reviewed application release while processes remain stopped. Start the API, worker, then delivery (and the model service when used). Verify `/readyz`, the current schema/migration state, heartbeat freshness, and a small approved application-level smoke check. Record the release and backup location.

## Restore and rollback

Restore only while every process using the database is stopped. Use `python -m backend restore --from <verified-backup> --to <new-database-path>`; restore requires a new, non-existing target. Verify that target and its migration state before changing the configured `ASEC_DB_PATH` to it. Keep the previous database and backup intact until the owner authorizes cleanup. Never point restore at an existing database, and never treat a failed migration as permission for an automatic rollback. Full command and retention details are in [BACKUP_RESTORE.md](BACKUP_RESTORE.md).

## Controlled failure drill

Perform these drills only in an explicitly authorized maintenance window using a disposable host or isolated clone, synthetic database, and tested backup. Never terminate processes, fill storage, or restore over live production data as a drill. Keep production backups and databases untouched.

For each component separately, terminate its disposable process and confirm the supervisor restarts it; then verify the corresponding heartbeat and `/readyz` transition. To **fill the disk** for a disk-exhaustion simulation, use a disposable filesystem, bounded test volume, or quota dedicated to the drill—not the host filesystem or production database volume. Confirm the failure is visible, free only drill-owned test data, then restore the drill backup using `python -m backend restore --from <drill-backup> --to <new-disposable-path>` and verify readiness. Record observed restart times and follow-up actions. Do not use broad cleanup commands or delete files whose ownership is uncertain.

## Event-day roles and responsibilities

- Event lead: declares operational status, assigns on-call coverage, and authorizes maintenance or release freeze exceptions.
- API/database operator: monitors `/readyz`, database/storage capacity, backups, and approved upgrade/restore actions.
- Worker/delivery operator: monitors both heartbeats, queue progress, notification delivery, and restart/recovery.
- Release owner: verifies the approved build and rollback artifacts and enforces the freeze below.
- Communications contact: relays service status and user-facing incident updates without sharing personal data or credentials.

Assign named people and a backup contact before each event; this repository intentionally does not hard-code personnel.

## Release-freeze rule

Freeze production code, schema, configuration, and dependency changes before the event readiness review and keep the freeze in force for the event window. Only the event lead may authorize an emergency exception with a documented reason, tested backup, rollback owner, and verification plan. Routine upgrades and drills wait until after the event.
