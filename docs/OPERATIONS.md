# Operations

Use a managed profile for each service invocation. API and delivery must point at the same edition database. The AI/model subsystem is dormant and is not part of ordinary service startup.

## Readiness and service control

Before startup, run `python -m backend --profile <profile> doctor` and `db-status`. Start the API and delivery processes using the matching profile; Linux managed systemd units and Windows scheduled-task templates are in `deploy/`. Start delivery once per database. Stop both processes before migrations, restores and test resets.

Check `/readyz`, deployment profile identity, migration status, delivery heartbeat, available disk space and recent sanitized logs. Restrict log access and do not add personal data, tokens or secret values to diagnostics. In deployed environments verify TLS at the public reverse proxy, HSTS, and that trusted proxy CIDRs exactly match the proxy path. API source limits group clients that share an observed address; plan limits for festival NAT/Wi-Fi without widening proxy trust.

## Backup, upgrade and recovery

Follow [Database](DATABASE.md) for verified backups, migrations, restore-to-new-path and synthetic reset. Never automatically replace a live database after a failed migration. Keep the old profile and DB intact until the new profile passes `doctor`, database checks and an application sign-in rehearsal.

## Troubleshooting

| Symptom | First checks |
|---|---|
| API does not start | Selected profile, permissions to profile and parent paths, `doctor`, bind address, migration state and port ownership. Do not paste config or secrets into logs. |
| Sign-in rejected | Google provider enabled, verified institute email/domain and roster mapping; for sandbox only, testing profile, synthetic DB, loopback peer, no forwarding headers and configured development secret. |
| Notifications remain pending | Delivery process is running once against the same database; check sanitized delivery health and provider configuration. Sandbox notifications are simulated. |
| App reaches wrong edition | Compare selected profile/deployment identity and exported Android API settings; restart the app after switching backend DB. |
| Discord integration fails | Confirm optional integration is enabled, selected guild/application values, callback/interaction URL and bot permissions. Keep Discord unavailable from core sign-in. |
| Backup or migration fails | Stop writers, retain the source and backup, read sanitized error and recover to a new path. Do not edit SQLite directly. |

## Operational handoff

Record profile/edition ID, responsible operator, service health, last verified backup and recovery owner without recording secrets or roster values. A deployment switch is complete only after API, delivery, sign-in and notification checks succeed against the intended database.\n