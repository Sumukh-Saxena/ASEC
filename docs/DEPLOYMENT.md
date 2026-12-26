# Managed deployment

ASEC serves IIT Jodhpur festival operations. One active festival edition runs per installation; each edition uses an independent managed profile, database, roster and operational directories. The repository is `D:\ASEC`; configuration and writable operational storage live outside it under `D:\ASEC-Local` on Windows (or protected system/data locations on Linux).

## Layout and profiles

```text
D:\ASEC\                         source
D:\ASEC-Local\
  shared\firebase\              optionally shared public Android settings and protected server credential
  deployments\<festival-id>\    deployment.toml, secrets.env, data, roster, backups, logs
  testing\                       synthetic profile and disposable database
```

Use `deploy/deployment.toml.example` as the configuration reference. A managed profile selects the environment, database, backup/log locations, Firebase, Discord and policy. Secrets are held in the protected sibling `secrets.env` or referenced protected credential files. Never copy secret values into the repository, logs or documentation. Profile paths resolve relative to the profile directory. Production and deployed staging require HTTPS, normally terminated by the reverse proxy. The API should remain on loopback behind that proxy; configure only explicitly trusted proxy CIDRs and the stable shared rate-limit HMAC key. The proxy must set HSTS. Do not trust arbitrary forwarding headers or expose the API directly to the LAN.

## New edition

1. Create protected external storage and run `python -m backend deployment-init --root <external-root> --id <festival-id>`.
2. Configure `deployment.toml` and protected credentials. Keep `environment = "production"` or `"staging"` for deployed environments; use separate databases and provider credentials.
3. Run `python -m backend --profile <profile> db-init`, load reviewed verticals and roster, then run `doctor` and `db-status`.
4. Configure Firebase Google Sign-In and FCM. Firebase public Android settings can be shared or replaced when the package, project and OAuth configuration match. Export app settings using `python -m backend --profile <profile> android-config --to <external-file>`.
5. Discord bot ingestion, optional OAuth linking and `/task` require the selected guild/application configuration. Register slash commands with `python scripts/register_discord_commands.py --profile <profile>` only for a deliberately enabled live integration.
6. Start API and delivery as documented in [Operations](OPERATIONS.md). Do not start an AI worker for normal deployment.

## Existing installation migration

Inventory the selected profile, database, credentials and roster without exposing values. Stop every process using the database. Preserve an independently verified backup before migration or import. Move ordinary settings into TOML and secret values into the protected secret store. Use the guarded backup/import workflow in [Database](DATABASE.md); never copy only a live SQLite main file while WAL is active. Test the new profile and database before switching services. Keep the previous edition available under its retention policy.

## Synthetic Android sandbox

Use `python -m backend test-setup --root D:\ASEC-Local\testing`, then `doctor`, `db-status` and `serve-api` with its profile. The verified synthetic database, testing marker, loopback bind, development login secret and forwarding-header refusal are mandatory. Connect one USB Android debug build with `adb reverse tcp:8765 tcp:8765`; the app URL is `http://localhost:8765`. Simulated delivery stays offline. No production credentials or live providers are used. Release APKs do not contain the HTTP exception or development identity selector. See [Testing](TESTING.md).

## Platform notes

Windows examples and scheduled task templates are under `deploy/windows/`. Linux managed systemd templates are under `deploy/linux/managed/`. Both must run API and delivery with the same selected profile and external database. Restrict profile, secrets, credential and data ACLs to the service/operator identities. A deployment host, reverse proxy, real provider and physical-phone rehearsal still require environment-specific verification.\n