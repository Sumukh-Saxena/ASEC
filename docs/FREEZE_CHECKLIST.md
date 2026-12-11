# ASEC release-freeze checklist

**This document is a checklist, not evidence that a release is ready. Owner-run checks are pending.** Every owner-run item starts `PENDING`. Do not change a row to `PASS` without recording its date, responsible person, and evidence. Any `FAIL` or `PENDING` means release freeze sign-off is not complete.

Release candidate: ____________________  Version name/code: ____________________  Freeze window: ____________________

| Check | Status (PASS / FAIL / PENDING) | Date (UTC) | Responsible person | Evidence / notes |
| --- | --- | --- | --- | --- |
| Final owner-signed APK was built with the owner's production signing key; `apksigner verify --print-certs` succeeds; package, version name, version code, certificate fingerprint, and merged release manifest (`usesCleartextTraffic=false`) are verified. Record the final APK SHA-256. The S11 throwaway-signed verification APK is not a release candidate. | PENDING |  |  |  |
| Dry run completed on a second Android phone using the **same APK** identified above. Recompute/confirm the APK SHA-256 before installation; record phone model/Android version and the observed smoke-test outcome without recording credentials or personal data. | PENDING |  |  |  |
| Backup and restore drill completed on a disposable host or isolated clone with synthetic/non-production data. All database-using processes stopped: create and verify a backup, restore it to a new path, verify the restored database, test the disposable service against it, and restore the disposable configuration. **Never restore over the live database.** | PENDING |  |  |  |
| Production hostname resolves to the intended host; the HTTPS certificate matches the hostname and validates; the externally served `https://<production-hostname>/readyz` check returns ready. Record the hostname and sanitized check evidence, not secret configuration values. | PENDING |  |  |  |
| Firebase and Discord credentials remain untouched: no value was read, printed, copied, rotated, replaced, or committed during release preparation. Confirm only through owner-controlled records or sanitized presence/permission checks; **never read, print, or copy credential values**. | PENDING |  |  |  |
| API backward-compatibility rule is confirmed for this release: **backend changes are additive; existing response field names, types, and meanings are retained; the app tolerates unknown additional fields.** No breaking API change is included in the frozen backend. | PENDING |  |  |  |
| Contacts are populated with actual operational contacts and backups below; confirm who to call for event, API/database, worker/delivery, and release incidents. | PENDING |  |  |  |

## S12 verification prerequisites

These are still pending from the recorded S12 verification; do not infer success from the existence of templates or a passing isolated test.

| Check | Status (PASS / FAIL / PENDING) | Date (UTC) | Responsible person | Evidence / notes |
| --- | --- | --- | --- | --- |
| Backend full-suite gate: PENDING until green. The recorded S12 run had 2,362 passed and one failure in `test_trace_never_prints_a_phone_number`; its isolated rerun passed, but the full-suite gate remains unresolved until a complete run passes. | PENDING |  |  |  |
| Linux systemd validation: PENDING until the units are validated on a compatible Linux host with `systemd-analyze verify`; service account, environment-file permissions, database/WAL and backup write paths are checked. | PENDING |  |  |  |
| Caddy validation: PENDING until the configuration is validated on the deployed host and the actual public hostname/certificate check above succeeds. | PENDING |  |  |  |
| Gitleaks historical scan: PENDING until the full-history scan has run through CI (or an authorized local scanner); report only a redacted finding count and disposition. No historical scan result is currently recorded. Do not include secret contents in this checklist or its evidence. | PENDING |  |  |  |

## Who to call

**The owner must fill these fields with actual contacts. No names or numbers are prefilled.** Keep this document in its approved access-controlled location if contact details are considered sensitive.

| Responsibility | Primary contact name | Primary phone / call channel | Backup contact name | Backup phone / call channel |
| --- | --- | --- | --- | --- |
| Event lead / freeze authority |  |  |  |  |
| API and database operator |  |  |  |  |
| Worker and delivery operator |  |  |  |  |
| Release owner |  |  |  |  |
| Communications contact |  |  |  |  |

## Freeze decision

Freeze production code, schema, configuration, and dependency changes before the event readiness review and throughout the event window. Only the event lead may approve an emergency exception, with its reason, a tested backup, a rollback owner, and a verification plan recorded.

Freeze decision: **PENDING**  Event lead: ____________________  Date (UTC): ____________________

Do not declare the system operationally release-ready while any mandatory check, S12 prerequisite, contact, or freeze decision remains `PENDING` or `FAIL`. This checklist does not perform a phone test, backup/restore drill, deployment validation, credential check, or secret scan.
