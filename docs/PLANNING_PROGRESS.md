# ASEC Planning Progress (resume anchor)

Status: **Phase 9 in progress (2026-11-05)**. C5 done; W8, W9 and W7 next. Retention per
DR-07; sessions are 7 days. This file is the first thing a resumed session must read after
`AGENTS.md`.

## Resume rules
- Read `AGENTS.md`, `docs/SRS.md`, `docs/DECISIONS.md`, this file, then the document
  listed under "Next".
- Planning only: write under `docs/` (roadmap, phase plans, prompts); never edit
  `docs/SRS.md`, code, tests, migrations or committed plans; never open `.env` or
  `session-*.md`; never stage/commit/push.
- Every plan is finished and written to disk before the next starts; update this file
  after each document (Done / Next / Open questions).

## Done
- Step 0 baseline verified (2026-10-29): HEAD `fb5263d` "Phase 6 planning complete";
  clean tree; plain `pytest` 1016 passed; `ruff` clean; `mypy` 14 files clean;
  `python -m backend --version` = 0.0.1; migrations 0001–0015; Phase 6 §15 filled.
- `docs/ROADMAP.md` (511 lines): dependency graph, shared contracts, migrations 0016–0024,
  full 192-ID coverage table, consolidated OWNER table (34 items), recommended order,
  cross-check results.
- `docs/PHASE7_PLAN.md` (711 lines): foundations, 0016–0018 schema window, relevance
  retrofit, eligibility ON, task lifecycle FR-TSK-01..16, single visibility filter,
  mutations, OWNER O7-1..O7-7.
- `docs/PHASE8_PLAN.md` (447 lines): cross-vertical approvals, no migration, recipient
  snapshot + current role, first-decision-wins, decision history, staging, OWNER
  O8-1..O8-3.
- `docs/PHASE9_PLAN.md` (572 lines): PB-1 clock/settle-then-assign, PB-2 time basis,
  PB-7 late links, 0019–0021, worker, replay, REST Discord adapter, bucket parts, OWNER
  O9-1..O9-6.
- `docs/PHASE10_PLAN.md` (480 lines): HTTP adapter, request guard, evaluation harness,
  benchmark, 0022, AI-06 recommendation, OWNER O10-1..O10-6.
- `docs/PHASE11_PLAN.md` (500 lines): delivery/retry, rendering/list, FCM + OTP
  interfaces, announcement fan-out, 0023 incl. `notification_read`, OWNER O11-1..O11-5.
- `docs/PHASE12_PLAN.md` (521 lines): 0024 OTP/session/attempt schema, `auth.py`,
  transport + route surface, FR-AUT 12x4 matrix tests, NFR-SEC-03 filtering, dashboard
  payloads, OWNER O12-1..O12-7.
- `docs/prompts/PHASE7_EXECUTE.md` … `docs/prompts/PHASE12_EXECUTE.md` (310/221/245/249/
  241/250 lines): self-contained execution prompts with context reads, baseline, rules,
  authorization statement, approved decision IDs, OWNER placeholder, workstreams and
  checkpoints, tests+mutations, battery, read-only audit, §15 update, "stop and report;
  do not commit".
- Cross-check (2026-10-29): 192 distinct SRS IDs, 192 roadmap rows, 0 missing, 0 duplicate,
  0 extra (script over `docs/SRS.md` §6 table). Contradictions reconciled: FR-REV-10
  credited to 11 (delivery half), FR-UI-02..04 to OUT OF REPO with data half in 12,
  FR-ING-02/04/AI-03/NFR-SEC-04/AC-21/BR-05/09/NFR-AUD-03/NFR-CON-02 labelled reused;
  Phase 9 clock SQL seed conflict and replay time-basis wording fixed; Phase 10 provenance
  wording fixed; Phase 11 `mark_read` ownership check added.
- Phase 7 implemented and green (2026-10-30): C1–C6 checkpoints recorded in
  `docs/PHASE7_PROGRESS.md`; C1–C3 committed (`a1a2bd9`, `35b2f1e`), C4–W7 in the working
  tree (not staged). Final battery `1133 passed in 95.24s (0:01:35)`, `ruff` clean, `mypy`
  18 files clean, `python -m backend --version` = 0.0.1, 10/10 mutations red, audits clean;
  §15 filled in `docs/PHASE7_PLAN.md` (711 → 865 lines).
- Phase 8 executed and green (2026-11-03): W5 complete; full suite 1171 passed, `ruff`/`mypy`
  clean (19 files), 8/8 mutations red, audits clean, no migration added; §15 filled in
  `docs/PHASE8_PLAN.md` (447 → 564 lines). Nothing staged or committed.

## Next
- Phase 9 is in progress: C5 is done; W8, W9 and W7 are next in
  `docs/prompts/PHASE9_EXECUTE.md`. Optional: a test-typing cleanup slice (89 pre-existing
  mypy errors in tests); never blocking.

## Document order (do not reorder)
1. ROADMAP (done) → 2. PHASE7 (done) → 3. PHASE8 (done) → 4. PHASE9 (done) → 5. PHASE10
(done) → 6. PHASE11 (done) → 7. PHASE12 (done) → 8. prompts PHASE7..12 (done) →
9. cross-check/report (done).

## Open questions (owner, consolidated in ROADMAP §7)
- Phase 7 (O7-1..O7-7): pre-roster window; authorization of pinned-test updates;
  on-behalf agreement; cancel authority; Admin status override; role CHECK; optional
  typing cleanup.
- Phase 8 (O8-1..O8-3): Admin decides without being a recipient; current role vs snapshot;
  late attempt is a silent no-op.
- Phase 9 (O9-1..O9-6): Discord intake (REST polling recommended); token/test guild; worker
  defaults; replay export schema; clock seed/mode; part sizes.
- Phase 10 (O10-1..O10-6): wire contract; labelled set and labelling; accuracy thresholds
  for AI-06; models/hardware; retention per DR-07; 30 s P95 acceptance.
- Phase 11 (O11-1..O11-5): OTP delivery channel (settled: Discord DM from the ASEC bot, no
  SMS provider) vs EIR-04 FCM; FCM mode; retry defaults; vertical audience; deep-link scheme.
- Phase 12 (O12-1..O12-7): HTTP framework; route surface; 7-day sessions and OTP values;
  roster-edit gap; FR-AUT matrix approval; mobile app/TLS; retention per DR-07.

## Writing conventions
- Plans follow PHASE6_PLAN structure: 1 baseline, 2 scope/non-goals, 3 reuse, 4 design,
  5 migrations, 6 traceability, 7 tests/mutations, 8 workstreams, 9 OWNER items,
  10 ambiguities, 11 DoD battery, 12 risks/checkpoints, 13 verbatim appendix.
- All plans carry the Phase 6 constraints: single visibility filter (hidden PENDING and
  cancelled tasks), Admin-only eval export, shared denial recorder, mypy backend-only.
- Real command output only; never claim an unobserved test result.
- 2026-10-29 amendment 1: SRS §7 target table (lines 506–515) quoted verbatim in docs/PHASE10_PLAN.md and its appendix; the 'no accuracy target' claim removed from PHASE10_PLAN.md (§1, §9 O10-3, §10) and from ROADMAP.md §10; O10-3 marked answered.
- 2026-10-30 item 1: verified on disk (no further edit needed): PHASE10_PLAN.md §1 quotes SRS §7 lines 506–515, §9 O10-3 is marked ANSWERED with the five numeric targets, §10 item 1 states the targets exist; ROADMAP.md §10 records the correction. No "no accuracy target" sentence remains in either file.
- 2026-10-30 item 2: verified on disk: PHASE9_PLAN.md §4.5 now takes `sender_map` and `group_map`, derives IDs as `replay:<sha256(group|timestamp|sender label|content)[:32]>`, counts unmapped senders as `UNKNOWN_SENDER` in `counts_json`, adds tests R-1..R-8 (R-1 = sample replay with mapping yields eligible senders), and cites OWNER_ANSWERS O9-4.
- 2026-10-30 item 3: PHASE11_PLAN.md §4.3 replaced the legacy FCM HTTP key option with FCM HTTP v1 (O11-2 (b)); states the OWNER_ANSWERS dependency policy (optional `push` extra, exact pin ≥ 2 weeks old, confined to the sender module, core tests green without it, lazy import → `PushProviderNotConfigured`); updated O11-2 row, `test_fcm_sender.py` expectations, W4 gate and the risk row.
- 2026-10-30 item 4: PHASE12_PLAN.md baseline line, §2.2, §4.2 (heading now "REWRITE AT PHASE START") and §9 O12-1 now record the FastAPI-class choice in an optional `api` extra confined to `backend/api`; §4.2 carries a 9-point list of what the rewrite must cover and keeps the old stdlib text marked reference-only. Server section not rewritten.
- 2026-10-30 item 5: all six prompts PHASE7..PHASE12_EXECUTE.md now fill every `OWNER ANSWER:` line verbatim from docs/OWNER_ANSWERS.md (O7-1..O7-7, O8-1..O8-3, O9-1..O9-6, O10-1..O10-6, O11-1..O11-5, O12-1..O12-7). OWNER SUPPLIES items (O9-2, O10-2, O11-1 provider half, O11-5, O12-6) keep their item text and are marked STOP GATE. No empty `OWNER ANSWER:` line remains (grep verified).
- 2026-10-30 item 6: added `## SESSION BUDGET PROTOCOL` to each prompt PHASE7..PHASE12_EXECUTE.md (one workstream per session; append real results to `docs/PHASE{N}_PROGRESS.md` after each checkpoint, creating it if missing; no next workstream without being told; stop and report if not green; owner commits at each green checkpoint). Verified one block per file with the matching N.
- 2026-10-30 item 7: PHASE6_PLAN.md §15.8 heading changed from "uncommitted tree at `d83511d`" to "committed in `fb5263d`"; no other sentence in that file touched.
- 2026-10-30 item 8: ROADMAP.md §7 rewritten as an answer table (34 rows, O7-1..O12-7, each quoting docs/OWNER_ANSWERS.md; verified 34 rows / 34 unique) plus §7.1 listing the five OWNER SUPPLIES stop gates by phase (O9-2, O10-2, O11-1 provider half, O11-5, O12-6). §1's §15.8 observation marked resolved, §10's "fill-in block" sentence updated, and risks 5/8/12 aligned with O10-6/O11-2/O12-1.
- 2026-10-30 consistency pass (no new scope): PHASE11_PLAN.md §4.4 and §10.1 no longer say the OTP channel is unresolved (O11-1 answered); §9 O11-1 now shows the answer; PHASE11/PHASE12 prompts' dependency-rule bullets now state the optional `push`/`api` extras. No code, migration or test touched; nothing staged or committed.

- 2026-11-06 W7: mutation battery 15/15 killed (10 plan + M11-M15), every restore SHA-256 verified, plan §10 audits plus (a)(b)(c) and DoD battery run; full pytest 1432 passed in 312.64s, ruff/mypy clean, backend 0.0.1, fresh DB 0001-0021 re-apply []; docs/PHASE9_PLAN.md §15 written; owner run-live dry run not yet recorded; owner smoke (pre-filter) fetched=77 stored=77 duplicates=0 empty_content=3 with_mentions=12 with_reply=5; nothing staged or committed.
- 2026-11-09 Phase 11 Session B (W5 OTP sender, W4 FCM sender, W6 delivery tick): tests-first with observed RED for all three; full pytest 1623 passed in 313.03s, ruff All checks passed!, mypy clean in 31 files, backend 0.0.1, fresh DB 0001-0023 re-apply [], 15/15 mutations killed with SHA-256 restores, read-only audits clean, docs/PHASE11_PLAN.md section 15 written; pyproject.toml unchanged because PUSH_EXTRA_PIN was blank (owner step); nothing staged or committed.
- 2026-11-24 Phase 12 Session E (W7 closeout: E0 export/pause/Admin fixes, E1 21/21 mutations killed, E2 `openapi [--check]`, E3 audits/DoD): full pytest 2022 passed in 627.94s, ruff All checks passed!, mypy clean in 44 files, backend 0.0.1, fresh DB 0001-0026 re-apply [], 21/21 mutations red with SHA-256 restores, read-only audits clean, docs/PHASE12_PLAN.md section 15 written; nothing staged or committed.
- 2026-12-08 push delivery baseline: 2192 passed; ruff clean; mypy clean; openapi up to date; clean tree.
- 2026-12-08 push delivery plan approved: Q1 `docs/PLANNING_PROGRESS.md`; Q2 delete `PushEndpointConflict`; Q3 OS lock file; Q4 honour `DELIVERY` pause; Q5 serve-api DB rule; Q6 `WorkerSettings` backoff; Q7 `--once` tick exception exits 2; Q8 wording approved.
- 2026-12-08 push delivery RED: targeted 2 collection errors (`backend.delivery_lock` missing); 8 failures in existing files (token move x3, API move/delete x2, preflight x3).
- 2026-12-08 push delivery implementation: new `backend/delivery_lock.py`; token move semantics and `PushEndpointConflict` removed; `FcmPushSender.preflight`; `deliver` CLI; `push` extra + `constraints-push.txt`; docs `PUSH_DELIVERY.md`, `KNOWN_GAPS.md`, `PUSH_APP_SETUP.md`.
- 2026-12-08 push delivery targeted green: `test_push_endpoints`, `test_api_notifications`, `test_fcm_sender`, `test_delivery_lock`, `test_deliver_command` -> 79 passed.
- 2026-12-08 push delivery adjacent green: add `test_run_live`, `test_worker`, `test_system_control`, `test_openapi`, `test_notification_delivery` -> 158 passed.
- 2026-12-08 push delivery checks: `ruff check .` All checks passed!; `mypy` Success: no issues found in 49 source files; `openapi --check` up to date; `git diff --check` silent.
- 2026-12-08 push delivery mutations M1-M5: M1 token move keeps old owner -> `assert 3 == 4` (SHA A84D1035... restored); M2 preflight no-op -> both preflight tests failed (SHA 1E173966... restored); M3 skip OS mutex -> child `ACQUIRED` not `BUSY` (SHA 54844BFE... restored); M4 ignore `DELIVERY` pause -> sender called while paused (SHA AD69C964... restored); M5 `--once` tick error returns 0 -> `assert 0 == 2` (SHA AD69C964... restored).
- 2026-12-08 push delivery extras contract: `tests/test_api_imports.py` now asserts the approved `push` pins alongside `api` (full run had one failure on the old `{dev, api}` set before this update).
- 2026-12-08 push delivery full green (final bytes): `python -m pytest` -> 2224 passed in 1193.01s; `ruff check .` All checks passed!; `mypy` Success: no issues found in 49 source files; `openapi --check` up to date; `git diff --check` silent; nothing staged, nothing committed.
- 2026-12-08 push delivery mutations M6-M8: M6 log the device token -> `test_register_endpoint_does_not_log_the_token` failed (SHA A84D1035... restored); M7 treat every failure as retryable -> `test_401_is_permanent_and_never_copies_the_provider_message`, `test_403_is_permanent`, `test_any_other_4xx_is_permanent` failed (SHA 1E173966... restored); M8 start `deliver` without the key -> `test_deliver_without_service_account_exits_2_and_names_only_the_key` failed (SHA AD69C964... restored).
- 2026-12-08 push delivery 14-day pin audit: all 11 packages in `constraints-push.txt` pass; closest is `charset-normalizer==3.5.3` at 14.89 days, then `google-auth==2.63.1` at 16.14 and `certifi==2026.11.20` at 17.02.
- 2026-12-09 sprint U1: added caller-only `my_assignment` on `TaskSummary`/`task_payload` and `/tasks/<task_id>` `deep_link` on task notifications; 2240 pytest passed, ruff/mypy(Win+Linux)/openapi--check clean, 2 mutations verified.
- 2026-12-10 sprint S1: `PATCH /tasks/{id}` and `POST /proposals/{id}/edits` now use `_run_mutation` (replay/reuse/4xx-not-stored pinned); bounded once-per-hour `cleanup_due` runs after successful deliver and run-live ticks; notification-read/endpoint-delete/logout left unwrapped with repeat tests; full pytest exit 0 (2255 collected), ruff/mypy/openapi--check clean, `git diff --stat -- app` empty, 2 mutations verified.
  - Mutation 1 (delete an unexpired row): changed the cleanup predicate to `expires_at <= ? OR 1 = 1`; failing test `tests/test_s1_idempotency_mutations_and_cleanup.py::test_cleanup_due_is_bounded_throttled_and_keeps_live_rows`; `backend/api/idempotency.py` SHA-256 before `0BC30B3FE9F586C297D45F0AE29B3CAB1A9CE0BA3607D28B6E3AE9D41D6A35C9`, after `744128BED6A1EC1AB9A928472DD00E72100284A6389A7DA67ACEB706378F5111`; restored hash matches before, test green.
  - Mutation 2 (store a 4xx): removed the 2xx guard in `store`; failing test `tests/test_api_idempotency.py::test_store_never_writes_a_non_2xx_row`; `backend/api/idempotency.py` SHA-256 before `0BC30B3FE9F586C297D45F0AE29B3CAB1A9CE0BA3607D28B6E3AE9D41D6A35C9`, after `AC9F87C0CC57C9C2621BC9F0412C9E8B076720BE73D29575A853D13261B00410`; restored hash matches before, test green.
- 2026-12-10 S3: wrote `tests/test_api_verticals.py` first for four-role access, unauthenticated 401, exact seeded verticals, and no extra fields; implementation pending.
- 2026-12-10 S3 tests-first RED: `.venv\Scripts\python.exe -m pytest tests/test_api_verticals.py -q` → 5 failed as expected because `/verticals` was not yet registered (404).
- 2026-12-10 S3 authorization: added `VERTICAL_LIST` for all four signed-in roles and classified `GET /verticals` in `backend/api/matrix.py`.
- 2026-12-10 S3 handler: implemented authenticated `GET /verticals` with an id-ordered `SELECT id, name` response only.
- 2026-12-10 S3 targeted GREEN: `.venv\Scripts\python.exe -m pytest tests/test_api_verticals.py -q` → 5 passed; exact route expectation now includes `/verticals`.
- 2026-12-10 S3 OpenAPI: `openapi --check` found expected drift; `.venv\Scripts\python.exe -m backend openapi` regenerated the export.
- 2026-12-10 S3 focused GREEN: vertical role/data tests, exact route table, and route-coverage suite → 10 passed.
- 2026-12-10 S3 mutation 1: removed vertical route classification; `test_every_registered_route_has_a_matrix_row` failed as expected, restored and reran green. `matrix.py` SHA-256 baseline/restored `9F3D12C984076B9C45D149F36F078B422A578DE10CAA2440D189537E35318EEB`, mutated `035357696AEC8991971E5D7BF2422F6A28761B20A99FBD22C3A8017D4AC577E8`.
- 2026-12-10 S3 mutation 2: added an extra `members` field; the exact-shape role test failed as expected, restored and endpoint suite reran green. `handlers.py` SHA-256 baseline/restored `4D4781DAFD007709A10C67619E77306B43953D6962D08013B7578AF1B9B4901B`, mutated `B9971EC03E2D6F8B83DFB4B64452D7665155B4D777D34CFB91A813780CDE4287`.
- 2026-12-10 S3 DONE: `pytest` 2261 passed in 738.99s; `ruff check .` All checks passed; mypy Success (49 source files); `backend openapi --check` up to date; the nonempty app diff is preexisting S1/S2/S2b work, and S3 changed no app files.
- 2026-12-11 S8 verified results: `pytest` 2,312 passed; Ruff all checks passed; mypy succeeded (52 source files); `backend openapi --check` up to date; `git diff --check` clean.
- 2026-12-11 S9 DONE: tests-first RED observed before `backend/heartbeat.py`; added read-only `/readyz`, migration status check and atomic UTC/interval heartbeat files. Focused tests: 119 passed; full `pytest`: 2,336 passed in 622.20s; Ruff, mypy (53 files), OpenAPI freshness and `git diff --check` passed. Both requested mutations were caught and restored; no migration, dependency, app changes, staging or commit.
- 2026-12-11 S10 DONE: test-first RED observed before `backend/backup.py`. Added verified SQLite online backup/restore, ownership-manifest retention with atomic no-overwrite publication, and read-only migration dry-run / migrate-with-backup CLI. Focused backup/migration/export tests: 51 passed; full backend suite: 2,354 passed in 738.59s. Ruff clean; mypy succeeded (54 source files); OpenAPI up to date; `git diff --check` clean. Verification-skipping and unowned-prune mutations both failed their tests as expected and were restored. No dependency or migration added; no files staged or committed. S10 supports DR-01 and the DR-07 backup-retention concern; the DR-07 deletion procedure remains outstanding.
- 2026-12-11 S12 DONE: test-first RED observed (9 expected failures before deployment/CI assets). Added Linux systemd units and FCM LoadCredential wrapper, Windows scheduled-task registration/runner, Caddy example, key-name-only configuration template, operations runbook, and CI pinned to four verified Action SHAs older than 14 days with backend/app checks and redacted full-history Gitleaks scan. Focused S12/API-import checks: 16 passed; S12 contracts reran 9 passed; Windows PowerShell parser passed. Full backend run: 2,362 passed / 1 failed of 2,363 collected; the unrelated `test_trace_never_prints_a_phone_number` passed when rerun alone. Ruff, mypy (54 files), OpenAPI freshness, app typecheck/lint/Jest (29 suites / 242 tests), and diff check passed. Both mutations were caught and restored. Linux systemd/Caddy validators and local Gitleaks were unavailable; no tasks registered. Supports NFR-REL-04, NFR-SEC-01, NFR-SEC-06; Linux deployment, trust CIDRs/secrets configuration, and S13 owner drill remain operational work.
