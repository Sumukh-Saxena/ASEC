# Sprint handoff (canonical source of truth)

`.agent/HANDOFF.md` is retained as the original historical handoff; use this file for current status.

## Status
Current unit: S13 checklist implemented; owner validation pending
Last updated: 2026-12-11

## Baseline (first session)
- `git log --oneline -n 5`: HEAD `9c0fc78 chore(types): make mypy pass with and without the push extra`
- `ruff check .`: All checks passed!
- `mypy`: Success: no issues found in 49 source files
- `mypy --platform linux`: Success: no issues found in 49 source files
- `backend openapi --check`: openapi: up to date
- `pytest -q`: exit 0 in 5m18s (2224 dots)
- `app` (`npm run typecheck; npm run lint; npm test -- --runInBand`): typecheck & lint clean, 13 suites / 121 tests passed (with `C:\Users\sumuk\AppData\Roaming\fnm\node-versions\v24.16.0\installation` on PATH)

## Units (in order; stop after each unless the owner says CHAIN)
- [x] U1  Backend: my_assignment on task reads + deep links for task notifications   (AUTO)
- [x] U2  App: validated API reads (notifications, tasks, volunteer + AH dashboards)  (AUTO)
- [x] U3  App: integration recording of those reads against the real backend         (AUTO)
- [x] U4  App: role-based home, shared screen states, notification inbox             (AUTO)
- [x] U5  App: volunteer task list and detail, accept / deny / claim / status        (AUTO)
- [x] U6  App: push tap opens the right screen                                       (AUTO)
- [x] U7  App: AH create task and created-task progress                              (AUTO)
- [ ] U8  Owner: real-phone test checklist and fix pass                              (OWNER)

## Sprint 2 units (do in order; one per session; stop after each)
- [x] S0   Fix the owner's real-phone findings (docs/PILOT_FINDINGS.md)                 (AUTO) SKIPPED 2026-12-10: docs/PILOT_FINDINGS.md absent; owner confirmed skip.
- [x] S1   Backend: idempotency for task edit and proposal edit; schedule key cleanup   (AUTO) DONE 2026-12-10
- [x] S2   App: edit task and reassign, with stale-edit conflict handling               (AUTO) DONE 2026-12-10
- [x] S2b  App integration: compiled-client create → edit → reassign                    (AUTO) DONE 2026-12-10
- [x] S3   Backend: GET /verticals (read-only list for pickers)                         (AUTO) DONE 2026-12-10
- [x] S4   App: cross-vertical create, approvals, Head overview                         (AUTO) DONE 2026-12-10
- [x] S5   App: resend code, Settings screen, inbox filter, first-50 notices            (AUTO) DONE 2026-12-10
- [x] S6   Backend: consent record and privacy notice endpoints (new migration)         (REVIEW; DONE 2026-12-10)
- [x] S7   App: consent screen gate                                                     (AUTO; DONE 2026-12-10)
- [x] S8   Backend: client-address handling, per-address rate limit, security headers   (REVIEW; DONE 2026-12-11)
- [x] S9   Backend: /readyz and worker/deliver heartbeats                               (AUTO; DONE 2026-12-11)
- [x] S10  Backend: backup, restore, migrate-with-backup commands                       (REVIEW; DONE 2026-12-11)
- [x] S11  App/native: release signing from outside the repo, versioning, RELEASE.md    (REVIEW; DONE 2026-12-11)
- [x] S12  Ops files: deploy templates, RUNBOOK.md, CI hardening                        (REVIEW; DONE 2026-12-11)
- [ ] S13  Owner: second phone test, failure drill, release freeze checklist            (OWNER)

## Facts learned (save anything that took effort to find: paths, names, conventions)
- Node/npm on this machine is via fnm: `C:\Users\sumuk\AppData\Roaming\fnm\node-versions\v24.16.0\installation` must be prepended to `$env:PATH` in non-interactive shells.
- `_render_event` in `backend/notification_delivery.py` renders all 9 task events with `deep_link=None` currently.

## S11 completion (REVIEW; approved 2026-12-11)
- Release signing reads only external Gradle user properties or `ASEC_RELEASE_*` environment variables; missing release configuration fails with an actionable message and debug builds continue using the debug signer. Android version `1.0` / code `1` has one source in `app/android/release-version.properties`.
- Added `docs/RELEASE.md`, including prompted key generation, external storage, the key-loss uninstall/reinstall warning, version bumping, short-path build, signature/version checks and distribution guidance. Metro canonicalizes the project root and watches the alias so builds work from a Windows drive alias.
- Tests: initial S11 configuration tests were RED before implementation; final targeted tests passed (2 suites / 7 tests). Full app Jest passed (29 suites / 242 tests); typecheck, lint and `git diff --check` passed.
- Android verification from the short alias: debug and release builds succeeded. Release used only a throwaway temporary PKCS12 keystore; `apksigner verify --print-certs` succeeded; APK metadata was `com.asec.app`, version `1.0` / code `1`; merged release manifest had `usesCleartextTraffic=false`. The temporary key and credentials were removed. The ignored release APK remains signed with that throwaway key and must not be distributed.
- No owner signing material was accessed. No files staged or committed.
- Next unit: S12 (ops files, RUNBOOK.md, CI hardening; REVIEW).

## S12 mini-plan (REVIEW; approved 2026-12-11)
- Scope: original Sprint 2 S12 only — Linux systemd/API-worker-delivery units and FCM wrapper; Windows scheduled tasks; Caddy and key-name-only environment examples; `docs/RUNBOOK.md`; CI pins, app checks and secret scanning.
- Requirements supported: NFR-REL-04, NFR-SEC-01 and NFR-SEC-06. S12 is operational readiness work, not a new direct SRS requirement.
- Tests first: `tests/test_s12_ops.py` checks deployment assets, restart/hardening, secret handling, runbook coverage, full-SHA pins, app checks and redacted secret-scanning configuration.
- RED observed: `.venv\Scripts\python.exe -m pytest tests\test_s12_ops.py -q` → 9 failed because the S12 deployment/runbook files and CI requirements are absent.
- Implementation keeps database/WAL and backup paths writable, enables readiness expectations for supervised processes, and never includes secret values in the environment example or scanner reports.
- Windows verification will parse the task-registration script without registering tasks. Linux systemd and Caddy validation will be reported unavailable on this Windows host if their validators remain absent.
- Mutation checks: remove a service restart directive; add a value to the environment example. Each must fail the contract test, then be restored and pass.
- Gate: focused S12 tests, full backend pytest once, Ruff, mypy, OpenAPI freshness, app typecheck/lint/tests, and `git diff --check`.
- Files expected: `deploy/linux/*`, `deploy/windows/*`, `deploy/Caddyfile.example`, `deploy/asec.env.example`, `docs/RUNBOOK.md`, `.github/workflows/ci.yml`, `tests/test_s12_ops.py`, `docs/SPRINT_HANDOFF.md`, and the S11 progress reconciliation in `docs/APP_PROGRESS.md`.
- No new application/runtime dependency, no host task registration, no real credentials, no destructive production drill, no staging or commit.
- Changed: `tests/test_s12_ops.py` — added S12 contract checks first; RED observed (9 failed).
- Changed: `docs/APP_PROGRESS.md` — reconciled S11 completion from the observed S11 verification report; S11 is now checked in the queue.
- Changed during S12 implementation: Linux systemd units and FCM wrapper; Windows scheduled-task registration and runner; Caddy and key-name-only env templates; runbook; pinned CI backend/app/secret-scan jobs; S12 tests; deployment-readiness update.
- Focused checks: `.venv\Scripts\python.exe -m pytest tests\test_s12_ops.py tests\test_api_imports.py -q` → 16 passed. Both Windows deployment scripts parsed successfully with `System.Management.Automation.Language.Parser`; tasks were not registered.
- S12 mutation 1: changed API unit `Restart=on-failure` to `Restart=always`; `test_linux_units_restart_harden_and_keep_sqlite_paths_writable` failed as expected. Restored the original unit; SHA-256 matches `3F70B44DE5411CEF99EEAB05BCA41C4108DD6C81C09B6C130DE12A7775D31C9E`.
- S12 mutation 2: temporarily assigned a dummy value in `asec.env.example`; `test_environment_example_contains_keys_only` failed as expected. Restored the file; SHA-256 matches `A60F7C8BC3AF1BD6729CC91BCF1D07407C8C835792DF5146B6FEEEA398FEB40E`. Reran `tests/test_s12_ops.py` → 9 passed.
- Reconciliation: the first full-suite attempt exposed the existing CI extra contract and a test collected before the S12 environment-template update. CI now installs `.[dev,api]`; the later full-suite run is the final result of record.
- Final backend run: 2,362 passed, one unrelated `tests/test_demo_pipeline.py::test_trace_never_prints_a_phone_number` failure where the generated trace matched a phone-shaped digit sequence; rerunning that test alone passed. No demo/test behavior was changed because it is outside S12. Total collected: 2,363.
- Final gates: Ruff passed; mypy succeeded on 54 backend source files; OpenAPI export was current; `git diff --check` passed; app typecheck/lint passed and Jest passed (29 suites / 242 tests); focused S12/API-import checks passed (16 tests), then S12 contracts passed again (9 tests). Windows PowerShell syntax parsed. Systemd and Caddy validators are unavailable on this Windows host; no task was registered and no Gitleaks history scan ran locally (CLI absent).
- CI action-age check (2026-12-11): pinned checkout v7.0.1 (released 2026-07-20), setup-python v7.1.0 (2026-10-22), setup-node v7.1.0 (2026-10-08), and gitleaks-action v3.0.0 (2026-05-30); each release is older than 14 days. Pins are full verified commit SHAs in `.github/workflows/ci.yml`. The Gitleaks job scans full history with redaction and disables comments, artifacts, and summaries; an organization-owned repository may need the GITLEAKS_LICENSE secret configured in GitHub Actions.
- S12 files: `.github/workflows/ci.yml`, `deploy/asec.env.example`, `deploy/Caddyfile.example`, `deploy/linux/asec-api.service`, `deploy/linux/asec-worker.service`, `deploy/linux/asec-deliver.service`, `deploy/linux/with-fcm-service-account`, `deploy/windows/Register-AsecTasks.ps1`, `deploy/windows/Run-AsecProcess.ps1`, `docs/RUNBOOK.md`, `docs/ASEC_Deployment_Readiness.md`, `tests/test_s12_ops.py`, plus this handoff and the S11 reconciliation in `docs/APP_PROGRESS.md`.
- S12 done; no stage/commit. S13 checklist is now implemented; all owner-run phone, restore-drill, deployment, credential, contact, and freeze checks remain pending.
- 2026-12-11 S13 implementation started: added `tests/test_s13_freeze_checklist.py` first; RED result pending. U8 remains a separate unchecked owner item.
- S13 test-first RED: `.venv\Scripts\python.exe -m pytest tests\test_s13_freeze_checklist.py -q` → 6 failed as expected because `docs/FREEZE_CHECKLIST.md` did not exist.
- S13 implementation: created `docs/FREEZE_CHECKLIST.md`. It records the exact APK identity/SHA for the second-phone dry run, disposable backup/restore safety, production hostname/certificate/`/readyz`, untouched-credential confirmation without values, the additive API compatibility rule, actual contact slots, evidence/date/owner/status fields, release freeze, and pending S12 qualifications. No owner check is marked passed.
- S13 focused-test correction: first GREEN attempt found the checklist omitted several exact contract phrases; clarified owner-signed APK, same-process stop and compatibility language, and made each S12 prerequisite explicitly `PENDING`. Rerunning focused tests remains required.
- S13 checklist wording correction: explicitly records Android version code as part of final APK verification.
- S13 verification: `.venv\Scripts\python.exe -m pytest tests\test_s13_freeze_checklist.py -q` → 6 passed. Mutation 1 weakened the exact-APK identity wording; `test_checklist_covers_final_owner_signed_apk_and_exact_second_phone_dry_run` failed. Mutation 2 removed the prohibition on restoring over the live database; `test_checklist_requires_disposable_backup_restore_and_protects_live_data` failed. Both mutations were restored; original checklist SHA-256 before/after is `0C74F6017388CECC17EF29601433996C5D87A235E8FDC085CA9A1018C984CEBF`.
- S13 precommit lint follow-up: Ruff's `--diff` showed one extra blank line after the test import; removed it. Final Ruff and full test gate rerun pending.
- S13 implementation scope: documentation and its contract test only. No APK was built/signed; no phone, production host, credential, backup, restore, failure drill, systemd/Caddy validation, or Gitleaks scan was performed. Checklist items remain `PENDING`; S13 is not operational release-ready.
- U7 remains done. U8 remains separate and unchecked; S13 does not close it implicitly.
- `TaskSummary` in `backend/tasks.py` and `task_payload` in `backend/api/serializers.py` are the single read-model path for `GET /tasks`, `GET /tasks/{id}`, and volunteer dashboard `tasks`/`open_tasks`.

## Earlier app-unit history (reconciled 2026-12-11)
U7 DONE.
Files for U7:
- Created: `app/src/screens/CreateTaskScreen.tsx`, `app/src/screens/AhCreatedTasksScreen.tsx`, `app/src/screens/AhCreatedTaskDetailScreen.tsx`, `app/__tests__/screens/u7AhTasks.test.tsx`
- Changed: `app/src/api/contract.ts`, `app/src/tasks/tasksApi.ts`, `app/src/navigation/RootNavigator.tsx`, `app/__tests__/screens/u5VolunteerTasks.test.tsx`, `docs/APP_SCREENS.md`, `docs/APP_PROGRESS.md`
U8 remains open and unchecked: Owner real-phone test checklist and fix pass. S13 does not close U8 automatically; no U8 completion evidence was found.

## Sprint 2 current unit state
S1 DONE (2026-12-10). S2 DONE (2026-12-10). S2b DONE (2026-12-10). S3 DONE (2026-12-10). S4 DONE (2026-12-10). S5 DONE (2026-12-10). S6 DONE (2026-12-10).

S5 completion evidence:
- Files: `app/src/screens/SignInFlow.tsx`, new `SettingsScreen.tsx` and `usePushState.ts`, inbox/list screens, API contract/client, RootNavigator, role mapping, tests, integration fixture/script, `docs/APP_SCREENS.md`, `docs/KNOWN_GAPS.md`, and `docs/APP_PROGRESS.md`.
- `GET /me/manager` accepted through the compiled client; observed shape matched fixture. Settings works for Volunteer, AH, Head and Admin; manager null/error/retry are handled. App version reads `app/package.json`; push status and `Linking.openSettings()` are shown; sign-out is available.
- Resend uses `POST /auth/otp`, shows a 30-second cooldown and neutral guidance for success and `RATE_LIMITED`; test covers enabling again after cooldown and changing roll number.
- Inbox All/Unread uses `unread_only`; read row remains visible in Unread until refresh. My tasks, Open tasks and Created tasks show the first-50 note only when their `has_more` flag is true. No Load more or paging was added.
- `docs/KNOWN_GAPS.md` records the 50-row cap and need for future backend paging/progress route for beyond-50 Created task progress.
- Gates: `npm.cmd run typecheck` clean; `npm.cmd run lint` clean; `npm.cmd test -- --runInBand` 24 suites / 222 tests passed; targeted restored S5 tests 2 suites / 16 tests passed; `npm.cmd run test:integration` GREEN, all observed shapes matched.
- Mutations: removed the cooldown disabled condition; `s5SignInAndSettings.test.tsx` failed as expected (expected disabled=true, got false), restored and targeted S5 tests green. Inverted the filter query; both All/Unread assertions failed as expected, restored and targeted S5 tests green.
- S5 changes remain unstaged; no files staged or committed.
- 2026-12-10: Updated `docs/APP_PROGRESS.md` with S5 completion and exact gate summary.
- 2026-12-10: Added S5 controls to `docs/APP_SCREENS.md`; updated role-home and inbox legacy tests for Settings navigation and the visible Unread filter while preserving row/badge assertions.
- 2026-12-10: Final repository check `git diff --check` clean after removing HomeScreen's trailing blank line; working tree remains unstaged.

## S6 approved decisions and progress
- Approved scope: general consent record `{person, notice_version, accepted_at, hash of exact served text}`; no IP address or device data. Newer version requires fresh consent; append-only and unique by `(person_id, notice_version)`; no withdrawal in S6.
- `GET /privacy-notice` is public and returns `{version, text}`. `GET /me/consent` is self-only and returns `{required_version, accepted_version, accepted_at}`. `POST /me/consent {notice_version}` is self-only, idempotent for the same version, and conflicts on a stale version.
- If either `PRIVACY_NOTICE_VERSION` or `PRIVACY_NOTICE_FILE` is missing, consent is unconfigured: public GET and POST return `NOT_FOUND`; consent GET returns all-null versions/timestamp. No route is gated by consent.
- Production `serve-api` must refuse the configured placeholder marker. The shipped notice placeholder begins `LEGAL REVIEW REQUIRED`.
- S6 tests first: added `tests/test_api_consent.py`, `tests/test_migrations_consent.py`, and CLI placeholder-startup tests. Targeted test-first RED observed: missing routes/table and no production placeholder refusal.
- Added `backend/db/migrations/0028_consent_records.sql`, `backend/privacy.py`, API route/matrix and startup wiring, placeholder notice, and S6 known-gap entries.
- Added tests for schema integrity, config absent/partial behavior, exact served-text hashing, version rollover, stale-version conflicts, self-only routes, idempotent retries, and production placeholder refusal; updated existing schema-version assertions for migration 0028.
- Production placeholder validation is in the API app factory so the checked file is loaded once and the same text is hashed/served.
- Targeted pass: consent API + migration tests, production placeholder acceptance/refusal tests, route coverage and authorization-matrix tests all passed.
- OpenAPI export generated at `docs/api/openapi.json`; `python -m backend openapi --check` reported up to date. Response schemas document the public notice, consent status, and repeat acceptance payload.
- Mutations caught: changing the insert to record `person_id + 1` failed the exact owner/hash row assertion; bypassing current-version comparison made the stale request return 201 instead of 409. Both mutations were restored.
- Restored targeted gates: Ruff clean, mypy clean (50 source files), and targeted consent/migration/CLI/route/OpenAPI test modules passed.
- First full `pytest` run: 2268 passed, 1 failed, 11 errors; all 11 setup errors shared one stale migration list in `test_migrations_task_schema.py`, and the single failure was its fixture plus `test_api_routes.py`'s exact path list. Updated migration 0028 and the two new route paths; both affected test modules pass targeted.
- S6 changes touch no `app/` paths. The requested literal `git diff --stat -- app` will still show the pre-existing S5 unstaged app changes; they were present at S6 start and are intentionally left unstaged per the user's instructions.
- Final S6 gate: `.venv\Scripts\python.exe -m pytest` passed (2280 tests); `.venv\Scripts\python.exe -m ruff check .`, `.venv\Scripts\python.exe -m mypy` (50 source files), `.venv\Scripts\python.exe -m backend openapi --check`, and `git diff --check` passed. OpenAPI was exported to `docs/api/openapi.json`.
- S6 implementation: new forward-only migration 0028 and `backend/privacy.py`; public exact-text notice endpoint, self-only consent read/write, per-person/version append-only storage and exact UTF-8 SHA-256; startup refuses production when the configured notice contains the placeholder marker. Missing/partial notice config remains unconfigured and does not gate any route.
- S6 mutation evidence: assigning consent to another person's ID failed the row owner assertion; accepting a stale version failed with 201 rather than expected 409. Both mutations were restored and targeted tests passed after restoration.
- S6 known gaps recorded: general consent does not itself satisfy FR-REV-08, reviewer must decide notice content, no withdrawal, no enforcement before AI processing, and DR-07 deletion must include `consent_record`.
- No files staged or committed.

## S7 app consent gate (AUTO; approved 2026-12-10)
- Added validated clients for `GET /me/consent`, `GET /privacy-notice`, and `POST /me/consent`.
- Fresh sign-in and session restoration check backend consent before exposing authenticated screens. Missing configuration or current acceptance allows entry; otherwise the exact backend notice is shown. Consent API failures keep the user outside the app and offer Retry / Sign out.
- Push registration, foreground retry and push-intent navigation wait until consent resolves. No client-side consent flag or copied notice text was added.
- Tests: `s7Consent.test.ts`, `s7ConsentGate.test.ts`, `s7PrivacyConsentScreen.test.tsx`; targeted RED observed before implementation. Focused S7 / session / API checks passed (5 suites / 46 tests), `npm.cmd run typecheck`, `npm.cmd run lint`, and full Jest (27 suites / 235 tests) passed. No files staged or committed.
- S6's server-side enforcement gap remains: before enabling AI processing, the backend must enforce consent. The general consent record also does not itself satisfy FR-REV-08, and the notice remains marked for legal review.
- Next unit: S11 (app/native release signing, versioning and RELEASE.md; REVIEW).

S8 completion evidence (2026-12-11):
- Requirement: NFR-SEC-06 (per-person and per-source-address authentication limits; HTTPS deployment requirement). Proxy trust, durable shared limiting and response headers are operational safeguards supporting NFR-SEC-06.
- Added `backend/api/client_address.py`: socket-peer identity by default; X-Forwarded-For only when the direct peer is in explicit `API_TRUSTED_PROXY_CIDRS` (empty by default); strict right-to-left trusted-chain parsing; IPv4/IPv6 and IPv4-mapped canonicalization; HMAC-SHA256 address identity.
- Added `backend/api/source_rate_limit.py` and migration `0029_auth_source_attempts.sql`: atomic `BEGIN IMMEDIATE` SQLite reservation shared across processes/restarts; defaults 100 OTP and 300 verify attempts per 900 seconds; strict expiry cleanup, bounded table, rejected attempts do not grow storage, database errors fail closed. Existing per-person limits remain in place.
- API startup requires stable `API_RATE_LIMIT_HMAC_KEY` (minimum 32 UTF-8 bytes), never generates one; Uvicorn proxy rewriting is disabled. App adds `nosniff`, `no-store` and `no-referrer`; it does not emit HSTS. `docs/API_SECURITY.md` documents key generation/rotation, proxy configuration, venue-NAT implications and HSTS at the TLS proxy; `docs/KNOWN_GAPS.md` records operational risks.
- Tests first: new client-address, source-limit, response-header and migration tests; initial focused run was RED on missing S8 modules. A later OpenAPI regression test was RED because schema generation lacked the required key, then passed after the schema-only configuration fix. Focused S8 suite: 33 passed.
- Final gates: `.venv\Scripts\python.exe -m pytest` → 2312 passed in 486.78s; `.venv\Scripts\python.exe -m ruff check .` → all checks passed; `.venv\Scripts\python.exe -m mypy` → success, 52 source files; `.venv\Scripts\python.exe -m backend openapi --check` → up to date; `git diff --check` → clean.
- No app changes, staging or commits.

## S9 implementation (AUTO; approved 2026-12-11)
- Scope is the original Sprint 2 `/readyz` and process-heartbeat slice only; the separately numbered operational-foundations work in `docs/PHASE9_PLAN.md` is out of scope.
- RED observed before implementation: new readiness/heartbeat tests failed collection because `backend.heartbeat` did not exist.
- Implemented public `/readyz` with read-only SQLite access, a no-write migration status check, fixed reason codes, optional process expectations (default false), and heartbeat freshness based on the actual interval stored in each file.
- Heartbeat files use unique same-directory temp paths and atomic replacement; transient concurrent replacement collisions retry. `run-live` and `deliver` write only after successful ticks, including one-shot mode; the files include the UTC completion instant and actual configured/CLI interval.
- Focused regression: 119 passed across readiness, heartbeat, live/delivery commands, route classification and CLI tests. Mutations caught: ignoring stale age made the stale-heartbeat test fail; adding the database path to the response made the diagnostic-leak test fail. Restored both mutations and reran the affected tests green.
- OpenAPI was regenerated and `backend openapi --check` reports up to date. Full gate: `.venv\Scripts\python.exe -m pytest` → 2336 passed in 622.20s; Ruff all checks passed; mypy success in 53 files; `backend openapi --check` up to date; `git diff --check` clean.
- No migration or dependency was added. `/healthz` behavior is unchanged. No app files changed; no files staged or committed.
- Next unit: S11 (app/native release signing, versioning and RELEASE.md; REVIEW).

## S5 mini-plan (AUTO; approved 2026-12-10)
- Requirements: FR-ROS-03 (OTP sign-in), FR-NOT-07 (in-app notifications), FR-UI-02–04 (role dashboards and notifications). SRS has no Settings-specific requirement; approved scope is read-only name, role, verticals, manager, push status, system settings link, app version, and sign-out. No privacy row (S7).
- Tests first: resend cooldown/neutral response/different-roll navigation; Settings manager null/error, profile/push/system-settings/version/sign-out; inbox All/Unread, refresh, unread count and stable row after marking read; first-50 notices for My tasks, Open tasks and Created tasks.
- Resend: 30-second visible cooldown; reuse `POST /auth/otp`; never reveal whether a roll number exists; show “Use a different roll number”. Owner chose identical neutral wait guidance after successful and `RATE_LIMITED` resend outcomes, keeping the UI from exposing the backend's per-roll rate-limit distinction.
- Settings: new screen for all roles, manager via existing `GET /me/manager` (null/error must not break screen), push status and `Linking.openSettings()`, app version from `app/package.json`, and sign-out.
- Inbox filter: All/Unread through existing `unread_only`; a row marked read in Unread stays visible until next refresh.
- No Load more or backend paging in S5. Add the exact “Showing the first 50. More are not shown in this version.” note when `has_more` is true on My tasks, Open tasks and Created tasks. Add `docs/KNOWN_GAPS.md` entry that these lists cap at 50 and Created tasks beyond 50 lack per-volunteer progress without a future paging/progress endpoint.
- Two requested mutation checks: allow resend during cooldown (test must catch it), and one filter mutation (select a reasonable regression).
- Proposed files: `app/src/screens/SignInFlow.tsx`, new `app/src/screens/SettingsScreen.tsx`, `app/src/screens/NotificationInboxScreen.tsx`, `app/src/screens/VolunteerTasksScreen.tsx`, `app/src/screens/AhCreatedTasksScreen.tsx`, `app/src/navigation/RootNavigator.tsx`, `app/src/roles/roleConfig.ts`, auth/dashboard API contracts and clients as needed, tests under `app/__tests__/screens/`, `docs/APP_SCREENS.md`, new `docs/KNOWN_GAPS.md` entry, `docs/APP_PROGRESS.md`, this handoff. No backend changes or dependencies.
- Tests first, then implementation. Two mutation checks: allow resend during cooldown (must fail the cooldown test), and invert the Unread filter query (must fail the filter test).
- Gate: app typecheck, lint, targeted and full Jest, integration. No backend changes or dependencies.

S4 mini-plan (AUTO; app only):
- Requirements: FR-XV-01–06, FR-UI-03–05, FR-TSK-09; use existing backend routes and preserve server authority.
- Tests first: create S4 screen/API tests for same- vs cross-vertical task creation, pending-approval feedback, approval list/detail/decision behavior, Head home/overview, and Head reassign people; update APP_SCREENS rows with test coverage.
- Add typed, validated app contracts for `GET /verticals`, approvals list/detail/decision, and `GET /dashboard/head`; use the existing API client and idempotency helper.
- Extend create UI with task type and responsible-vertical selection; pending responses say “Sent for approval.” Add AH/Head approval list/detail and decision actions, showing existing decisions without buttons.
- Add Head overview from its dashboard tasks/progress and cross-vertical tasks; Head home actions are Vertical overview, Approvals, Notifications; AH home gains Approvals and count; Admin remains notifications-only.
- Reassign picker uses AH dashboard `volunteers` for AH/Admin sessions and Head dashboard `people` for Head sessions; S4 report records Admin's actual available list.
- Extend `test:integration` with a cross-vertical request through app clients (raw HTTP only if needed to seed setup); report if it cannot be seeded.
- Idempotency: retrying the same decision/body after a network failure reuses its key; changing the decision body gets a new key. Decision controls disappear after a recorded decision.
- Gate: typecheck, lint, Jest, and integration; no new dependencies.
- Expected files: app contracts/API/screens/navigation/tests, `docs/APP_SCREENS.md`, `docs/APP_PROGRESS.md`, `app/scripts/integration.js` and shape fixture if needed, this handoff. No unresolved requirement questions.
- Created `app/__tests__/screens/s4CrossVertical.test.tsx` first, covering cross-vertical create, approval decisions, Head overview and role home actions.
- Extended the S4 test-first file to pin that the Head reassign picker loads the Head dashboard `people` list.
- Test-first RED: `npm.cmd test -- --runInBand __tests__/screens/s4CrossVertical.test.tsx` → suite failed because the S4 ApprovalDetailScreen module did not exist.
- Changed `app/src/api/contract.ts`: S4 vertical, approval, and Head dashboard shapes/endpoints; create requests now model cross-vertical fields.
- Changed `app/src/dashboard/dashboardApi.ts`: validators and typed methods for verticals, approvals/decisions and the Head dashboard.
- Changed `app/src/screens/CreateTaskScreen.tsx`: task type/responsible vertical picker and pending-approval result.
- Create-screen source vertical selection no longer refetches dashboards; target default is selected from the first source vertical's other IDs.
- Created `app/src/screens/ApprovalsScreen.tsx`: pending-first approval request list.
- Created `app/src/screens/ApprovalDetailScreen.tsx`: approve/confirm-deny, optional message, idempotent action retry and no controls after a decision.
- Created `app/src/screens/HeadOverviewScreen.tsx`: read-only Head task progress and cross-vertical task list.
- Changed `app/src/roles/roleConfig.ts`, `app/src/screens/HomeScreen.tsx`, and `app/src/navigation/RootNavigator.tsx`: AH/Head approval access/counts, Head overview navigation, and Head detail routing.
- Changed `app/src/screens/AhCreatedTaskDetailScreen.tsx`: Head detail and reassign volunteers now load from Head dashboard `tasks` and `people`; Admin continues to receive the AH dashboard's own `volunteers` list.
- Decision retry rule corrected in this plan: identical request retries must reuse the same idempotency key; a changed body gets a fresh key, matching the backend mutation contract.
- Changed `docs/APP_SCREENS.md`: documented cross-vertical creation, approvals, Head overview, and role-specific reassign data sources.
- Admin result: compiled `GET /dashboard/ah` succeeds for `FAKE-ADMIN-01`, with zero `volunteers` because the fake Admin has no direct-report volunteers (direct reports are Heads); Admin home remains notifications-only.
- S4 screen evidence: `s4CrossVertical.test.tsx` covers cross-vertical request payload/pending feedback, approvals list and detail decisions, hidden controls after decision, retry idempotency, Head overview, and Head people picker; U4 test updated for AH/Head approvals and Admin home.
- S4 gate: `npm.cmd run typecheck` clean; `npm.cmd run lint` clean; `npm.cmd test -- --runInBand` 21 suites / 203 tests passed; `npm.cmd run test:integration` GREEN, including `POST /tasks (cross-vertical)` accepted with `approval=PENDING`, decision accepted as `APPROVED`, Head dashboard response matched, Admin AH dashboard accepted with 0 volunteers.
- S4 files: `app/src/api/contract.ts`, `app/src/dashboard/dashboardApi.ts`, `app/src/screens/CreateTaskScreen.tsx`, new `ApprovalsScreen.tsx`, `ApprovalDetailScreen.tsx`, `HeadOverviewScreen.tsx`, `app/src/roles/roleConfig.ts`, `app/src/screens/HomeScreen.tsx`, `app/src/navigation/RootNavigator.tsx`, `app/src/screens/AhCreatedTaskDetailScreen.tsx`, tests and `app/scripts/integration.js`, `app/__tests__/fixtures/real-api-shapes.json`, `docs/APP_SCREENS.md`, this handoff.

S3 mini-plan (AUTO; backend only):
- Requirements: FR-AUT-01, FR-AUT-05, FR-AUT-06; `GET /verticals` returns only `{verticals:[{id,name}]}` to any signed-in role.
- Tests first: new `tests/test_api_verticals.py` covers all four roles, unauthenticated 401, exact seeded rows, and exact field set; update route-table expectation only if its exact-route assertion requires it.
- Implement one read-only handler using the existing `vertical` table, plus an explicit all-role authorization operation and route mapping.
- Add `/verticals` to the OpenAPI export and regenerate it if required.
- Gate once: targeted S3 test while developing; final `pytest`, `ruff check .`, `mypy`, `backend openapi --check`, and `git diff --stat -- app` empty.
- Mutation checks: remove the authorization route entry and add a member field; each must be caught by the relevant test, then restore and rerun green.
- Files expected: tests, `backend/api/handlers.py`, `backend/api/matrix.py`, route-table test if needed, OpenAPI export, `docs/PLANNING_PROGRESS.md`, this handoff.
- Risks: route authorization mapping or OpenAPI generated output may need an additional explicit update; no unresolved requirement questions.
- Created `tests/test_api_verticals.py` first: coverage for all roles, unauthenticated access, seeded rows, and exact fields.
- Test-first RED: `.venv\Scripts\python.exe -m pytest tests/test_api_verticals.py -q` → 5 failed because `/verticals` returned 404 before implementation.
- Changed `backend/api/matrix.py`: explicit `VERTICAL_LIST` operation for all four signed-in roles and GET route classification.
- Changed `backend/api/handlers.py`: `/verticals` authorizes the signed-in caller and selects only `id,name` ordered by id.
- Targeted tests: `.venv\Scripts\python.exe -m pytest tests/test_api_verticals.py -q` → 5 passed.
- Changed `tests/test_api_routes.py`: included `/verticals` in the exact registered-route expectation.
- OpenAPI: initial `openapi --check` reported drift; `.venv\Scripts\python.exe -m backend openapi` regenerated `docs/api/openapi.json`.
- Focused GREEN: `.venv\Scripts\python.exe -m pytest tests/test_api_verticals.py tests/test_api_routes.py::test_route_table_is_exactly_the_classified_routes tests/test_api_route_coverage.py` → 10 passed.
- Mutation 1 (auth route classification): removed `("GET", "/verticals")` from `ROUTE_OPERATIONS`; `test_every_registered_route_has_a_matrix_row` failed for missing route; restored and targeted test passed. `matrix.py` SHA-256 before/restored `9F3D12C984076B9C45D149F36F078B422A578DE10CAA2440D189537E35318EEB`; mutated `035357696AEC8991971E5D7BF2422F6A28761B20A99FBD22C3A8017D4AC577E8`.
- Mutation 2 (extra member field): added `members: []` to each response item; `[Admin]` case of `test_every_signed_in_role_gets_only_seeded_vertical_ids_and_names` failed on the unexpected field; restored and all 5 endpoint tests passed. `handlers.py` SHA-256 before/restored `4D4781DAFD007709A10C67619E77306B43953D6962D08013B7578AF1B9B4901B`; mutated `B9971EC03E2D6F8B83DFB4B64452D7665155B4D777D34CFB91A813780CDE4287`.
- Ruff requested import ordering in `tests/test_api_verticals.py`; reordered imports after the full pytest run (no behavior changed).
- Final gate: `.venv\Scripts\python.exe -m pytest` → 2261 passed in 738.99s; `.venv\Scripts\ruff.exe check .` → all checks passed; `.venv\Scripts\mypy.exe` → success, 49 source files; OpenAPI check → up to date.
- `git diff --stat -- app` remains nonempty because S1/S2/S2b app changes are intentionally unstaged from the prior slice; S3 changed no app files.
- S3 files: created `tests/test_api_verticals.py`; changed `backend/api/handlers.py`, `backend/api/matrix.py`, `tests/test_api_routes.py`, `docs/api/openapi.json`, `docs/PLANNING_PROGRESS.md`, and this handoff.
- 2026-12-10: S3 mini-plan recorded; continuing tests-first.

S2 mini-plan (AUTO; app only):
- Contract first: `tasksApi` gains `editTask(taskId, {version, description?, people_needed?})` and `reassignTask(taskId, {version, add, remove})` using the existing idempotency-key helper; validators for the edit/reassign responses; no backend change.
- UI: `AhCreatedTaskDetailScreen` gains Edit, Reassign (and Cancel already exists) shown only for Admin/Head/AH-creator on an active task; server refusal (`FORBIDDEN`) shows a message and keeps the screen usable.
- Edit form: description + people_needed (open tasks); Save busy-aware with one key per press reused on retry; Discard confirms when dirty; stale version `CONFLICT` shows the exact message plus Reload and Apply-my-changes-again (new key, new version).
- Reassign: pick a replacement from the AH dashboard `volunteers` list, confirm, `remove` the current (typically denied) assignee and `add` the chosen one; Head/Admin use dashboard data and the report names what is missing.
- Tests: new `app/__tests__/screens/s2TaskEditAndReassign.test.tsx` plus contract tests; one row per new control in `docs/APP_SCREENS.md`, each with a test.
- Mutations: retry sends a fresh key; Apply-my-changes-again sends the old version.
- Gate: typecheck, lint, `npm test -- --runInBand`, `npm run test:integration` (extend with create → edit → reassign only if cheap).
- Risks: no new dependency; keep Sprint 1 response shapes intact; Cancel already exists.

S1 gate (observed this session):
- `.venv\Scripts\python.exe -m pytest -q` → exit 0; 2255 collected (2240 baseline + 15 new), all passed. The first full run failed `tests/test_api_imports.py::test_no_module_imports_the_transport_package_at_module_scope`; fixed with lazy composition-root imports, then full run green.
- `ruff check .` → All checks passed!; `mypy` → Success: no issues found in 49 source files; `backend openapi --check` → up to date; `git diff --stat -- app` → empty.
- Mutations: unexpired delete (`0BC30B…35C9` → `744128…5111`, test failed, restored) and store-4xx (`0BC30B…35C9` → `AC9F87…0410`, existing store test failed, restored).

S1 notes for the report:
- `POST /notifications/{id}/read`, `DELETE /push-endpoints/{id}` stay unwrapped; repeats are 200 (read flag flips false, same endpoint body). `POST /auth/logout` is also unwrapped; its repeat is a defined 401 because the token is already revoked (pinned by `tests/test_api_routes.py::test_logout_revokes_the_session_and_a_second_logout_is_a_401`), never a 5xx and never an idempotency row.
- Cleanup runs after successful `run-live` and `deliver` ticks, once per hour per process, `IdempotencySettings.cleanup_batch` rows per run.

## S1 files
- Created: `tests/test_s1_idempotency_mutations_and_cleanup.py`.
- Changed: `backend/api/handlers.py`, `backend/api/idempotency.py`, `backend/__main__.py`.

### S2 files
- Created: `app/__tests__/screens/s2TaskEditAndReassign.test.tsx`.
- Changed: `app/src/api/contract.ts`, `app/src/tasks/tasksApi.ts`, `app/src/screens/AhCreatedTaskDetailScreen.tsx`, `app/src/screens/messages.ts`, `app/src/navigation/RootNavigator.tsx`, `app/__tests__/screens/u7AhTasks.test.tsx` (fake gains `edit`/`reassign` stubs), `app/__tests__/screens/u5VolunteerTasks.test.tsx` (same stubs), `docs/APP_SCREENS.md`, `docs/APP_PROGRESS.md`.

S2 gate (observed this session):
- `npm run typecheck` → clean.
- `npm run lint` → clean (`--max-warnings=0`).
- `npm test -- --runInBand` → 20 suites, 195 tests, all passed.
- `npm run test:integration` → GREEN, every observed shape matched the fixture (integration was not extended with PATCH/reassign; the responses reuse `TaskResponse`, and a safe reassign needs a duplicate-free volunteer pair — recorded as a gap).
- Mutations (both on `app/src/screens/AhCreatedTaskDetailScreen.tsx`, SHA-256 `3AD3F233…C29A3A` before/after):
  1. Retry uses a fresh key: made Save always create a new key; failing test `s2TaskEditAndReassign.test.tsx::S2 edit task > saves with the loaded version and reuses one key when the user retries` (line 306, expected key equal, received two keys); mutated hash `479ADFC9…1379CA`; restored and green.
  2. Apply again sends the old version: replaced `latest.task.version` with `body.expected_version`; failing test `s2TaskEditAndReassign.test.tsx::S2 edit task > on a stale version shows the exact message and applies again with a new version and key` (line 421, expected 2, received 1); mutated hash `725C3D91…396B9`; restored and green.
- Note: the visibility test now uses `it.each` (3 cases) instead of a render/unmount loop; RNTL 14 left the previous root as `null` for the third render in one test.

S2 permission rule (plausible UI, server authoritative): Admin, the creator, or a Head in the task's responsible vertical, and `cancellation === 'ACTIVE'`; matches backend `_require_task_owner`. `FORBIDDEN` shows the shared message and leaves the form usable.

## Facts learned addendum
- `backend/__main__.py` must import `backend.api.*` lazily inside functions (`tests/test_api_imports.py`); a module-scope import fails the suite.
- A second logout with the same token is a defined 401, not 204 (existing contract).

## Log (one line per file written or decision made)
- 2026-12-09: Created .agent\HANDOFF.md
- 2026-12-09: Baseline battery all green; wrote U1 mini-plan
- 2026-12-09: Created tests/test_u1_my_assignment_and_deep_links.py (tests first)
- 2026-12-09: Implemented my_assignment in backend/tasks.py + backend/api/serializers.py, and /tasks/<id> deep links in backend/notification_delivery.py; 34 targeted tests green
- 2026-12-09: Mutation checks passed (caller isolation -> RED/restored GREEN; notification_id vs task_id -> RED/restored GREEN); ruff, mypy (Win/Linux), openapi --check all green; running full pytest
- 2026-12-09: U1 DONE — full pytest 2240 passed in 16m28s, appended 1 line to docs/PLANNING_PROGRESS.md
- 2026-12-09: Started U2; wrote U2 mini-plan in handoff
- 2026-12-09: Created app/__tests__/api/u2ApiReads.test.ts (tests first)
- 2026-12-09: Implemented U2 (validators, contract, notificationsApi, tasksApi, dashboardApi); 19 new tests green; 2 mutations verified; full app gate 14 suites / 140 tests green; appended 1 line to docs/APP_PROGRESS.md
- 2026-12-09: Started U3; wrote U3 mini-plan in handoff
- 2026-12-09: Created app/__tests__/api/u3Fixture.test.ts (tests first)
- 2026-12-09: U3 DONE — extended integration.js and real-api-shapes.json; test:integration GREEN, 2 mutations verified, typecheck/lint/jest (15 suites, 144 tests) green; appended 1 line to docs/APP_PROGRESS.md
- 2026-12-09: Started U4; wrote U4 mini-plan in handoff
- 2026-12-09: Created app/__tests__/screens/u4HomeAndInbox.test.tsx (tests first)
- 2026-12-09: U4 DONE — role-based home, ScreenState, NotificationInboxScreen, APP_SCREENS.md; 2 mutations verified; typecheck/lint/jest (16 suites, 156 tests) green; appended 1 line to docs/APP_PROGRESS.md
- 2026-12-09: Started U5; wrote U5 mini-plan in handoff
- 2026-12-09: Created app/__tests__/screens/u5VolunteerTasks.test.tsx (tests first)
- 2026-12-09: U5 DONE — VolunteerTasksScreen, TaskDetailScreen, task mutations, 2 mutations verified; typecheck/lint/jest (17 suites, 165 tests) & test:integration green; appended 1 line to docs/APP_PROGRESS.md
- 2026-12-09: Started U6; wrote U6 mini-plan in handoff
- 2026-12-09: Created app/__tests__/push/u6DeepLinkNavigation.test.tsx (tests first)
- 2026-12-09: U6 DONE — deepLink.ts, pushController.ts, firebaseMessaging.ts, RootNavigator.tsx; 2 mutations verified; typecheck/lint/jest (18 suites, 172 tests) green; appended 1 line to docs/APP_PROGRESS.md
- 2026-12-09: Started U7; wrote U7 mini-plan in handoff
- 2026-12-09: Created app/__tests__/screens/u7AhTasks.test.tsx (tests first)
- 2026-12-09: U7 DONE — CreateTaskScreen, AhCreatedTasksScreen, AhCreatedTaskDetailScreen, 2 mutations verified; typecheck/lint/jest (19 suites, 179 tests) & test:integration green; appended 1 line to docs/APP_PROGRESS.md
- 2026-12-10: S0 SKIPPED (no docs/PILOT_FINDINGS.md; owner confirmed); appended Sprint 2 queue; started S1
- 2026-12-10: Created tests/test_s1_idempotency_mutations_and_cleanup.py (tests first)
- 2026-12-10: Wrapped TASK_EDIT and PROPOSAL_EDIT in _run_mutation; added CleanupThrottle/cleanup_due; wired cleanup into run-live and deliver; full suite caught the lazy-import rule, fixed with function-local imports
- 2026-12-10: S1 DONE — full pytest exit 0 (2255 collected), ruff/mypy/openapi --check green, 2 mutations verified; appended 1 line to docs/PLANNING_PROGRESS.md
- 2026-12-10: Created app/__tests__/screens/s2TaskEditAndReassign.test.tsx (tests first); added contract + tasksApi edit/reassign, canManageTask, screen edit/reassign UI, RootNavigator me, APP_SCREENS rows
- 2026-12-10: S2 DONE — typecheck/lint clean, jest (20 suites, 195 tests) & test:integration GREEN, 2 mutations verified; appended 1 line to docs/APP_PROGRESS.md

## S2b mini-plan (AUTO; app integration only)
- Extend the compiled-client integration to sign in FAKE-AH-01, FAKE-VOL-01 and FAKE-VOL-03.
- Through compiled `HttpTasksApi`, create an EXPLICIT task assigned to VOL-01, PATCH its description, then reassign VOL-01 to VOL-03, using current versions and distinct idempotency keys.
- Keep raw HTTP limited to fixture/setup needs; report actual status/acceptance of PATCH and reassign.
- Add shape fixture entries for create, edit and reassign; do not record personal values or tokens.
- Retain the existing volunteer action test coverage for accept, deny, claim, start and complete.
- Update S4 handoff requirement: Head picker uses Head dashboard people; state what Admin dashboard provides.
- Gate: `npm run test:integration`; stop after S2b. No staging or commit.
- Risk: real API may reject reassign if the backend seed or request body differs from assumptions; report observed response without bypassing the app client.

## S2b files / log
- Created `docs/SPRINT_HANDOFF.md` by copying existing `.agent/HANDOFF.md` as the source of truth; this consolidates rather than reconstructs sprint history.
- 2026-12-10: S2b started; S1 and S2 status carried forward from `.agent/HANDOFF.md`.
- Changed `app/scripts/integration.js`: compiled-client sign-ins and create → PATCH → reassign workflow; rate-limit probe moved from VOL-03 (now a workflow participant) to VOL-05.
- Adjusted workflow ordering after first real run: verify volunteer reads before reassigning away VOL-01, preserving existing read-shape checks.
- Changed `app/__tests__/fixtures/real-api-shapes.json`: shape entries for create, edit and reassign.
- Changed `docs/APP_PROGRESS.md`: recorded the completed S2b real-backend integration evidence.
- S4 handoff requirement: Head reassign uses Head dashboard `people`; S4 report must state what Admin gets (Admin home is notifications-only).
- Gate evidence: `npm.cmd run test:integration` (from `app`, with fnm Node v24.16.0 on PATH) → exit 0; `GREEN: every observed shape matched`.
- Real backend acceptance: compiled client `POST /tasks` accepted; `PATCH /tasks/{id}` accepted (version 2); `POST /tasks/{id}/reassign` accepted (version 3), replacing FAKE-VOL-01 with FAKE-VOL-03. All response shapes matched the fixture.
- First integration attempt found that reassigning before the VOL-01 reads made the preexisting GET fixtures fail; reordered reassign after those read checks, then reran green.
- `.git/info/exclude` already had `.agent/` (verified by `git check-ignore -v .agent/HANDOFF.md`); left it intact.
- Volunteer behavior evidence: `u5VolunteerTasks.test.tsx` pins the state machine's five actions; its screen tests exercise Accept, Deny, Claim, Start and Complete. No `allowedTaskActions` implementation change was made in S2/S2b.
- Facts learned: use FAKE-VOL-05 for the rate-limit probe when FAKE-VOL-03 must authenticate as replacement; the compiled `HttpTasksApi` edit/reassign calls return the updated task and version, with 200 accepted by this seeded backend.
- S4: Updated existing DashboardApi test doubles after adding vertical, approval, decision, and Head dashboard methods.
- S4: Updated home and cross-vertical tests for AH approvals, Head overview/approvals, Admin notifications-only, and Head membership in the responsible vertical.
- S4: Extended integration.js to create an AH cross-vertical task, load and decide its approval as the responsible Head, and read the Head dashboard via compiled app clients.
- S4: Updated Head detail tests to provide Head dashboard task/people data and verified responsible-vertical access.
- S4 integration first attempt reached seed/API startup but stopped on missing response fixture keys; populated the new shape keys to collect actual compiled-client responses.
- S4: Added real API response shapes for verticals, cross-vertical create, approval list/detail/decision, and Head dashboard; corrected decision notified type to numeric notification count.
- S4 test amendment: pinned same-decision retry idempotency after a network failure; identical body uses same key per mutation contract.
- Facts learned: the approval decision's `notified` field is a numeric count; the compiled app contract/validator now matches the backend. Admin can read the AH dashboard, but the `volunteers` query is scoped to `reports_to = Admin`, so the seeded Admin sees no volunteers (its direct reports are Heads).
- S4 DONE (2026-12-10). Next unit: S5. No files staged or committed.
- Changed `docs/APP_PROGRESS.md`: recorded S4 completion and gate results.
- S5 tests first: created `app/__tests__/screens/s5SignInAndSettings.test.tsx`, `app/__tests__/screens/s5InboxAndListLimits.test.tsx`, and `app/__tests__/api/s5Manager.test.ts` before implementation; tests cover resend privacy/cooldown, Settings, inbox filtering and list-cap notices.
- S5 test-first RED: targeted S5 Jest failed as expected (missing SettingsScreen, manager endpoint/method, inbox filter calls, and first-50 notices).
- S5 implemented manager API/settings foundation, shared push-state hook, resend privacy guidance, inbox All/Unread filter, list-limit notice and KNOWN_GAPS entry.
- S5: added validated `GET /me/manager` to the app API and compiled-client integration shape; routed Settings for all roles and added a shared push-state hook.
- S5 targeted pass update: inbox filter/list-cap and manager API tests now pass; adjusted resend timer assertions to advance each one-second tick under Jest fake timers.
- S5 targeted tests: resend/Settings, inbox filter/list limits, and manager API now pass, including all-role Settings navigation; integration fixture pending observed `/me/manager` shape.

## S10 backend backup, restore and migrate-with-backup (REVIEW; approved 2026-12-11)
- Operational integrity slice supporting DR-01 and the backup-retention concern in DR-07; it does not implement the DR-07 deletion procedure.
- Added `backend/backup.py` and CLI commands `backup`, `restore`, and `migrate`. Backups use SQLite's online backup API, read-only integrity/row-count verification, atomic no-overwrite publication, and an atomically replaced ownership manifest. Pruning requires a valid strict-name manifest match; inconsistencies stop pruning.
- Restore verifies source and temporary copy and atomically publishes only to an absent target. Migration dry-run is read-only; real migration requires stopped DB users, publishes a verified backup first, and retains/reports it if migration fails. No automatic live-database restore.
- Added `docs/BACKUP_RESTORE.md` with retention behavior and owner restore drill. Deployment-readiness B5/H7 now describe the shipped local CLI and remaining scheduling/off-host limitations.
- Tests-first RED: `tests/test_backup_restore.py` initially failed collection because `backend.backup` did not yet exist.
- Focused S10/API regressions: `pytest -o addopts='' -q tests/test_backup_restore.py tests/test_db_migrations.py tests/test_export.py` → 51 passed in 5.63s; backup/restore-specific tests → 18 passed in 1.26s.
- Full backend suite: `pytest -o addopts='' -q` → 2,354 passed in 738.59s. `ruff check .`, mypy (54 source files), `backend openapi --check`, and `git diff --check` passed.
- Safety mutations: removing backup-copy verification caused its test to fail; allowing unmanifested strict-pattern files into retention caused the non-owned-file test to fail. Both mutations were restored. Windows execution covered concurrent WAL writing and concurrent backup publication.
- No migration, dependency, staging, or commit. S5–S9 working-tree changes remain preserved.
