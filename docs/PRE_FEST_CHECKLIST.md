# ASEC Pre-Fest Deployment and Verification Checklist

**Status rule:** Every check below starts `PENDING`. Record the date (UTC), operator name, and redacted evidence before marking `PASS`. Never paste tokens, passwords, service-account JSON, raw roll numbers, or raw Discord IDs into this file or shared logs.

## 1. Initial Deployment
- [ ] Host provisioned (always-on Linux VM or dedicated server with NTP time sync enabled and full-disk encryption).
- [ ] Dedicated non-privileged service account (`asec`) created; `/var/lib/asec` and `/var/backups/asec` owned by `asec` (`0750`).
- [ ] `/etc/asec/asec.env` populated from `deploy/asec.env.example` under root control (`0600` or `0640` group `asec`), including `ASEC_PRODUCTION=true`, `ASEC_DB_PATH`, `FESTIVAL_ID`, `FESTIVAL_END_DATE`, `API_RATE_LIMIT_HMAC_KEY`, `API_TRUSTED_PROXY_CIDRS`, `READYZ_EXPECT_WORKER=true`, `READYZ_EXPECT_DELIVERY=true`, `DISCORD_BOT_TOKEN`, and AI provider settings.
- [ ] `/etc/asec/firebase-service-account.json` provisioned as root-owned mode `0600` (matching the Android app's `google-services.json` Firebase project).
- [ ] Legal/institute-reviewed privacy notice placed at `PRIVACY_NOTICE_FILE` with `LEGAL REVIEW REQUIRED` removed and `PRIVACY_NOTICE_VERSION` set.
- [ ] Caddy reverse proxy configured from `deploy/Caddyfile.example` with the real API domain, automatic HTTPS enabled, `API_TRUSTED_PROXY_CIDRS` restricted to the proxy's loopback/peer CIDR, and HSTS (`Strict-Transport-Security`) confirmed on a real HTTPS response.
- [ ] Systemd units (`asec-api.service`, `asec-worker.service`, `asec-deliver.service`, `asec-backup.service`, `asec-backup.timer`) installed and enabled.
- [ ] If using the self-hosted model service: `asec-model.service` installed and enabled, `MODEL_SERVICE_*` keys populated in `/etc/asec/asec.env` (including `MODEL_SERVICE_OLLAMA_URL` for Ollama), backend `AI_BASE_URL`/`AI_MODEL_ID`/`AI_PROMPT_VERSION`/`AI_API_KEY` match the model service, and `GET http://127.0.0.1:9000/healthz` returns `200` (see `docs/MODEL_SERVICE.md`).
- [ ] Keep `asec-cleanup.timer` disabled. Off-host backup deletion is not implemented, so cleanup must remain fail-closed and must not run automatically.

## 2. Database Migration
- [ ] All services using `ASEC_DB_PATH` (`asec-api`, `asec-worker`, `asec-deliver`) confirmed stopped before migrating. The model service is stateless and does not use the database.
- [ ] Dry-run reviewed: `python -m backend migrate --db <db-path> --backup-dir <backup-dir> --dry-run`.
- [ ] Migration applied: `python -m backend migrate --db <db-path> --backup-dir <backup-dir>` (verifies and publishes a pre-migration backup first).
- [ ] Schema currency confirmed with zero pending migrations.

## 3. Backup Verification
- [ ] Automated backup timer (`asec-backup.timer`) active and firing every 15 minutes (`--keep 14` local retention).
- [ ] Off-host replication configured (sync `/var/backups/asec` to an encrypted off-server destination outside the repository and outside cloud-synced working trees).
- [ ] Owner restore drill executed on a non-production path:
  - `python -m backend backup --dest <backup-dir>`
  - `python -m backend restore --from <verified-backup> --to <new-path>`
  - Verified `PRAGMA integrity_check` = `ok`, expected schema/row counts, and API startup against the restored copy.

## 4. Backend Health Checks
- [ ] Services started in order: `asec-api` -> `asec-worker` -> `asec-deliver`.
- [ ] External HTTPS `GET /healthz` returns `200 {"status": "ok"}`.
- [ ] External HTTPS `GET /readyz` returns `200 {"status": "ready"}` (verifies DB reachability, current migrations, and fresh worker + delivery heartbeats).
- [ ] OpenAPI/docs endpoints remain disabled in production (`docs_url=None`, `redoc_url=None`, `openapi_url=None`).

## 5. Worker Health Checks
- [ ] `asec-worker` (`run-live`) logs show successful Discord polling cycles without `DiscordAdapterError` or `sqlite3.Error`.
- [ ] `asec-deliver` (`deliver`) logs show preflight passed (`FcmPushSender` signed token) and delivery ticks running without `PushProviderNotConfigured`.
- [ ] If using the self-hosted model service: `asec-model.service` is active, `GET /healthz` on the model service is OK, and backend worker logs show no persistent model-call failures.
- [ ] Admin backlog view (`GET /admin/backlog`) and `/admin/system` show expected state (processing and delivery not paused).
- [ ] Host clock verified via NTP (`timedatectl status`).

## 6. Notification Verification
- [ ] Test notification delivered end-to-end via `deliver` to a physical Android device over HTTPS API + real FCM.
- [ ] Foreground message behavior verified on device.
- [ ] Background/killed-app notification tap verified to open the target detail screen or inbox cleanly.
- [ ] Stale/unregistered token test or inspection confirms invalid tokens do not loop indefinitely.

## 7. Android Installation and Login
- [ ] `app/src/config.local.ts` updated with the real HTTPS `API_BASE_URL` (never `api.invalid.example`).
- [ ] `app/android/app/google-services.json` placed for the production Firebase project.
- [ ] Signed release APK built outside repo keystore (`npm run build:android:release`) and verified with `apksigner verify --print-certs` and `aapt2 dump badging` (`usesCleartextTraffic="false"`).
- [ ] Physical device installs APK, requests OTP, receives real Discord DM from ASEC bot, signs in, and accepts the Privacy Notice.

## 8. User and Role Setup
- [ ] Verticals seeded (`python -m backend vertical-load <csv> --db <db-path> --commit`).
- [ ] Roster CSV exported with `discord_user_id` and `phone` formatted as Text, validated with `roster-check`, and loaded once with `roster-load --commit`.
- [ ] Discord channels mapped to verticals (`import-groups --confirm`).
- [ ] Any wrong Discord ID corrected via `roster-correct --commit` (and old sessions/challenges revoked).

## 9. Failure Recovery
- [ ] Operator on-call roster assigned (Event lead, API/DB operator, Worker/delivery operator, Release owner, Comms contact).
- [ ] Emergency pause/resume tested (`/admin/system/pause`, `/admin/system/resume`) or documented in runbook.
- [ ] Rollback procedure rehearsed: stop all services -> `restore` from verified backup to new path -> update `ASEC_DB_PATH` -> restart services -> verify `/readyz`.

## 10. Final Go / No-Go Checks
- [ ] Release freeze active on code, schema, configuration, and dependencies.
- [ ] All automated checks green (`pytest`, `ruff`, `mypy`, app `typecheck`/`lint`/`jest`).
- [ ] All real-service smoke tests (Discord DM OTP, Discord channel ingestion, AI provider classification/proposals, FCM push on physical Android devices) passed.
- [ ] Event lead sign-off recorded.

## 11. Post-Festival Data Cleanup (DR-07)
- [ ] After `FESTIVAL_END_DATE` + `RETENTION_MONTHS`, stop `asec-api`, `asec-worker`, and `asec-deliver`.
- [ ] Keep the cleanup timer disabled. The current cleanup command deliberately reports incomplete and leaves all data untouched because off-host cleanup is not implemented.
- [ ] Do not claim DR-07 cleanup complete until local backups, configured exports, and off-host copies can all be validated and deleted; retain data until the three-month post-end date has passed.
