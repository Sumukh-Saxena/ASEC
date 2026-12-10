# Sprint handoff (canonical source of truth)

`.agent/HANDOFF.md` is retained as the original historical handoff; use this file for current status.

## Status
Current unit: S4 DONE
Last updated: 2026-12-10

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
- [ ] S5   App: resend code, Settings screen, inbox filter, Load more                   (AUTO)
- [ ] S6   Backend: consent record and privacy notice endpoints (new migration)         (REVIEW)
- [ ] S7   App: consent screen gate                                                     (AUTO)
- [ ] S8   Backend: client-address handling, per-address rate limit, security headers   (REVIEW)
- [ ] S9   Backend: /readyz and worker/deliver heartbeats                               (AUTO)
- [ ] S10  Backend: backup, restore, migrate-with-backup commands                       (REVIEW)
- [ ] S11  App/native: release signing from outside the repo, versioning, RELEASE.md    (REVIEW)
- [ ] S12  Ops files: deploy templates, RUNBOOK.md, CI hardening                        (REVIEW)
- [ ] S13  Owner: second phone test, failure drill, release freeze checklist            (OWNER)

## Facts learned (save anything that took effort to find: paths, names, conventions)
- Node/npm on this machine is via fnm: `C:\Users\sumuk\AppData\Roaming\fnm\node-versions\v24.16.0\installation` must be prepended to `$env:PATH` in non-interactive shells.
- `_render_event` in `backend/notification_delivery.py` renders all 9 task events with `deep_link=None` currently.
- `TaskSummary` in `backend/tasks.py` and `task_payload` in `backend/api/serializers.py` are the single read-model path for `GET /tasks`, `GET /tasks/{id}`, and volunteer dashboard `tasks`/`open_tasks`.

## Current unit state
U7 DONE.
Files for U7:
- Created: `app/src/screens/CreateTaskScreen.tsx`, `app/src/screens/AhCreatedTasksScreen.tsx`, `app/src/screens/AhCreatedTaskDetailScreen.tsx`, `app/__tests__/screens/u7AhTasks.test.tsx`
- Changed: `app/src/api/contract.ts`, `app/src/tasks/tasksApi.ts`, `app/src/navigation/RootNavigator.tsx`, `app/__tests__/screens/u5VolunteerTasks.test.tsx`, `docs/APP_SCREENS.md`, `docs/APP_PROGRESS.md`
Next unit: U8 (Owner: real-phone test checklist and fix pass)

## Sprint 2 current unit state
S1 DONE (2026-12-10). S2 DONE (2026-12-10). S2b DONE (2026-12-10). S3 DONE (2026-12-10). S4 DONE (2026-12-10).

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
