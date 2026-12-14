# FC/FCO Progress
PLAN_APPROVED: yes
Branch: feat/fc-fco
Status: S4a closed; S4b lifecycle and notification tests next
## Commands
- S2b: focused `.venv\Scripts\python.exe -m pytest tests\test_api_fcfco_tracking.py tests\test_notification_rendering.py tests\test_api_route_coverage.py tests\test_api_authorization_matrix.py tests\test_config.py` -> 169 passed in 114.35s; route-table regression rerun `.venv\Scripts\python.exe -m pytest tests\test_api_routes.py` -> 35 passed in 29.16s; full `.venv\Scripts\python.exe -m pytest` -> 2469 passed in 757.94s; `.venv\Scripts\ruff.exe check .` -> All checks passed; `.venv\Scripts\mypy.exe` -> Success, no issues found in 56 source files; `.venv\Scripts\python.exe -m backend openapi --check` -> openapi: up to date.
- S2a: focused `.venv\Scripts\python.exe -m pytest tests\test_api_fcfco_approvals.py tests\test_approval_service.py tests\test_api_approvals.py tests\test_notification_rendering.py tests\test_api_authorization_matrix.py tests\test_api_route_coverage.py tests\test_task_service.py tests\test_manual_tasks.py tests\test_review_service.py` -> 391 passed in 60.83s; full `.venv\Scripts\python.exe -m pytest` -> 2450 passed in 1421.62s; `.venv\Scripts\ruff.exe check .` -> All checks passed; `.venv\Scripts\mypy.exe` -> Success, no issues found in 55 source files; `.venv\Scripts\python.exe -m backend openapi --check` -> openapi: up to date.
- S2a legacy invalid-role proof: `tests/test_migrations_roster_integrity.py` (lines 206-207) inserts `admin`/`VOLUNTEER`/`Coordinator`/`Moderator` into a fully migrated database and expects `sqlite3.IntegrityError` matching `person_role_known`; 0031's widened CHECK admits only Admin/Head/AH/Volunteer/FC/FCO, so `Coordinator`/`Moderator` still fail. `tests/test_migrations_fcfco_roles.py` also proves invalid insert and update raise.
- Harness note: `pyproject.toml` sets `addopts = "-q"`; adding another `-q` makes `-qq` and suppresses the count. Final full runs here omit the extra flag so the summary line is captured.
- S3 final full suite `.venv\Scripts\python.exe -m pytest -p no:cacheprovider -o addopts=` -> 2548 passed, 1 failed, 8 errors in 744.10s. All non-demo tests pass; the one failure and eight errors are the known deferred CR1 `ASSIGNEE_NOT_ELIGIBLE` demo cases. Ruff `.venv\Scripts\ruff.exe check .` -> All checks passed; mypy `.venv\Scripts\mypy.exe --cache-dir $env:MYPY_CACHE_DIR` -> Success, no issues found in 58 source files; OpenAPI `.venv\Scripts\python.exe -m backend openapi --check` -> up to date. Focused S3 contracts -> 164 passed in 105.95s; correction regression pack -> 38 passed in 23.79s.
- S4a focused API/migration/matrix/rendering `.venv\Scripts\python.exe -m pytest -p no:cacheprovider -o addopts= tests\test_api_fcfco_escalations.py tests\test_migrations_fcfco_escalations.py tests\test_api_routes.py tests\test_api_route_coverage.py tests\test_api_authorization_matrix.py tests\test_notification_rendering.py` -> 201 passed in 62.09s. Targeted Ruff passed; mypy Success, no issues found in 59 source files; OpenAPI regenerated. Final full pytest was attempted twice but runtime reset prevented exit summaries; do not report either as a test result. After fixing the stale 0034 expectation, `.venv\Scripts\python.exe -m pytest -p no:cacheprovider -o addopts= tests\test_migrations_fcfco_announcements.py tests\test_migrations_fcfco_escalations.py tests\test_api_fcfco_announcements.py` -> 14 passed in 7.56s; targeted Ruff -> All checks passed.
- S4a closed. Independently verified by the owner/reviewer at 48cdf36 (backend code identical to e0b25a2; only scripts/run_tests_chunked.py and PROGRESS.md differ): 2,566 passed, 0 failed (excluding tests/test_demo_pipeline.py; its 1 failed + 8 errors are the known CR1 issue), ruff clean, mypy clean (59 files), openapi up to date.
- S1b: full pytest exit 0 with no failures; focused migration/push/API regressions reached 100% with no failures; Ruff, mypy (55 files), OpenAPI green.
- S1a: full pytest exit 0 with no failures; focused role/FCO tests 27 passed, matrix default-deny 2 passed; Ruff, mypy (55 files), OpenAPI green.
## Slices
- [x] S1a role model, default-deny allowlist, task ineligibility — done; Part 1 `9d5dbba`; Part 2 `e2afc7d`/`7a3f9e6`; full pytest exit 0, Ruff/mypy/OpenAPI green
- [x] S1b overview, Heads directory and auditable AH lookup — done; migration `891a4f1`, routes/models `e7b2442`, checks/regressions `1184cdf`/`86d84cd`/`920e622`; full pytest, Ruff, mypy, OpenAPI green
- [x] S2a FCO approval authority — done; implementation `2ec8cb4`, decision record `1b690cd`; 2450 passed, Ruff/mypy/OpenAPI green
- [x] S2b tracking read model and in-app nudges — done; implementation `0d869e1`; 2469 passed, Ruff/mypy/OpenAPI green
- [x] S2c FC festival-task assignment — base `f8c05a2`, routes/history-linked notifications `0a289a6`, migration expectations `2e7639a`; full pytest 2532 passed, 1 failed, 8 errors (deferred CR1 demo), Ruff/mypy/OpenAPI green
- [x] S3 announcement audience, feed, sent view and fan-out — done; migration 0034 `989187e`, implementation `5f31baf`, fixes `05d536e`/`e6f3a51`; full checks green except deferred CR1 demo (2548 passed, 1 failed, 8 errors)
- [x] S4a escalation record, eligibility and read APIs — owner/reviewer verified at 48cdf36: 2,566 passed, 0 failed excluding demo; Ruff/mypy/OpenAPI clean
- [ ] S4b escalation lifecycle and notifications — plan amended; last backend slice
- [ ] S5a role foundation/API contracts — after backend
- [ ] S5b overview, directory, announcements and FC task assignment UI — after backend
- [ ] S5c FCO coordination, approval and escalation UI — after backend
## Current slice
S4b escalation handling lifecycle and notifications. Create `pre-s4b`; write lifecycle, route authorization, approval-service delegation, notification delivery and privacy tests first. Then implement only S4b plan files. Any FCO may act; first Received sets handler label without locking others out; statuses move forward only. Finish with 10 test chunks (covers S4a), Ruff, mypy, OpenAPI.

## In-flight
S4a closed and pushed; `pre-s4b` tag pushed. Wrote S4b API tests for the complete forward lifecycle, independent FCO actors, stable first handler, action actor audit, notification recipients/privacy, FC denial, invalid skip transition, and use of the existing approval decision endpoint. Next run the focused API file to confirm expected red routes, then implement. Closing verification: chunks 1–10, then Ruff/mypy/OpenAPI; do not poll running commands.

RESUME HERE: S4b test-first work; add lifecycle and notification tests, then implement the plan.
- Pending at orientation was recorded once: S2c API/routes and hard-coded migration expectations are resolved; CR1 demo failure `ASSIGNEE_NOT_ELIGIBLE` remains deliberately deferred until backend slices finish.
## S1a Step 0 findings
- Role enum/validator: `backend/roster.py` `VALID_ROLES` and `_ROLE_BY_CASEFOLD`; `backend/api/matrix.py` `ROLE_ORDER`, `ALL_ROLES`, and four-column matrix.
- Additional role gates: `backend/approvals.py` Admin/AH/Head checks; `backend/proposals.py` eligible roles AH/Head; `backend/review.py` manual task and sender-role checks; `backend/tasks.py` role authorization; `backend/team.py`, `backend/visibility.py`, `backend/system_control.py`, and `backend/__main__.py` role checks/displays.
- Role CHECKs/triggers: `0001_core_roster.sql` only checks nonempty/trimmed role; `0016_roster_integrity.sql` has a role CHECK and `person_new_guards` BEFORE INSERT trigger on the temporary rebuild table, both limited to Admin/Head/AH/Volunteer. Trigger grep found no person update trigger and no other person-role trigger. Migration 0031 must recreate the widened CHECK/insert guard and preserve/recreate any applicable person insert/update triggers.
- API/app schemas: `docs/api/openapi.json` contains no explicit role enum; `app/src/roles/roleConfig.ts` has the four-key `RoleKey` union and normalizer; `app/src/api/contract.ts` models role fields as `string`.
- Notifications: `0008_notifications.sql` has free-text `event_type` and no event-type CHECK; it enforces exactly one subject among proposal/task/approval_request/announcement. Current event constants are in `backend/notification_events.py`. Planned additions: `FCO_COORDINATION_NUDGE` (S2b), `FESTIVAL_TASK_ASSIGNED` and `FESTIVAL_TASK_STATUS_CHANGED` (S2c), `FCO_ESCALATION_RECEIVED` (S4a), `FCO_ESCALATION_STATUS_CHANGED` (S4b); S2a reuses `CROSS_VERTICAL_DECISION`, S3 reuses `ANNOUNCEMENT`.
- Migration sequence: latest existing file is `0030_task_assignee_assigned_by.sql`; `0031` is next free and reserved for S1a.
- Work statuses confirmed from `backend/tasks.py` `WORK_STATUSES` and migration CHECKs: `NOT_STARTED`, `IN_PROGRESS`, `COMPLETED` (valid forward transitions only; COMPLETED is final).
- S1a default-deny test design: iterate currently registered routes from `ROUTE_OPERATIONS`; exact future feature route keys (AH contacts and festival-task routes) must be optional/excluded until their slices register them. S1a must not require those routes to exist; later slices add dedicated authorization tests.
## S1a additional requirements
- The 0031 migration test must prove FC/FCO inserts succeed with zero verticals and NULL `reports_to`, and invalid role inserts still fail; exercise/preserve applicable insert/update triggers.
- Roster CSV accepts FC/FCO with no vertical and no manager, and rejects FC/FCO rows with `reports_to`; CLI display includes both roles.
- S1a adds FC/FCO denial tests for the seven actor-role gate modules (approvals, proposals, review, tasks, team, visibility, system_control). `__main__.py` has no actor-role gate; test its role display instead. S2a later adds only FCO cross-vertical approval eligibility.

## Decisions
- `docs/fcfco/SPEC.md` is authoritative; preserve applicable SRS workflows.
- Preserve direct Head cross-vertical go-live (FR-XV-02); FCO is an additional decider only for pending AH cross-vertical requests, retaining target Head/AH recipients and first-decision-wins.
- FC/FCO may have zero vertical memberships and must have no `reports_to`; default-deny all routes outside the named allowlist. FC can never be an assignee. FCO is assignable only through FC festival-task assignment, never via vertical-task paths.
- Festival tasks: only the assigning FC can cancel, and only before completion or a prior cancellation; cancellation is terminal for the assignee, remains visible in assigned-to-me, and records actor/time/optional reason. No edit or re-assignment route. Cancellation reuses `FESTIVAL_TASK_STATUS_CHANGED`.
- FCO AH-contact lookup is deliberately open across any single selected vertical: active AH name/phone only, one vertical ID per request, no bulk or all-AH list; store actor/vertical/time in a dedicated S1b access table, without phone numbers.
- Escalation eligibility is pending cross-vertical requests and live, not-completed cross-vertical tasks only.
- “Remind” means an explicit in-app nudge; no scheduled reminders.
- “All verticals” announcement audience snapshots vertical IDs at publication.
- Festival-level FC assignments use separate task/history storage because existing task rows require vertical IDs and encode vertical workflow invariants.
- No existing audit/event table fits AH contact reads (`authorization_denial` is denials-only; `task_history` is task-bound). Latest existing migration is 0030; 0031 is reserved for S1a roles, 0032 is S1b access logging, then 0033 festival tasks, 0034 announcements, 0035 escalations.
- Use one forward-only notification migration, included with S2c migration `0033_festival_tasks.sql`, to add festival-task subject support and any event CHECK/enum changes found at S1a Step 0; avoid repeated notification-table rebuilds. `0008_notifications.sql` has a free-text event type and no event-type CHECK, so planned event labels otherwise need no DB vocabulary migration.
- S2b nudge cooldown is `FCO_NUDGE_COOLDOWN_SECONDS` (default 14400 s = 4 h, validated positive), applied per same FCO + item + recipient. Recipients still cooling down are skipped; 409 only when every eligible recipient is skipped.
- S2b nudge audit is one `task_history` row per recipient: `field_name='FCO_COORDINATION_NUDGE'`, `new_value='<ITEM_TYPE>:<item_id>'`, `reason='NUDGE_RECIPIENT:<person_id>'`, FCO actor/time, NULL vertical. The notification dedupe key includes that history id so a later post-cooldown nudge is a new row while a retry still dedupes.
- S2b outstanding work means a live, not-completed cross-vertical task with no accepted assignment, any accepted assignment not completed, or finite OPEN capacity not fully accepted. Cancelled, denied and pending tasks are excluded. Tracking reports elapsed age and unresolved work only; it never calls a task overdue or invents a dependency.
## Deviations / open questions for the human
- `backend/__main__.py` is an operator CLI with no roster-actor role gate, so a refusal test per actor role is inapplicable there; its test covers FC/FCO role display. Dependency/delay reporting remains limited by absent explicit dependency edges and due dates.
- S1a implementation is authorized by the human-set `PLAN_APPROVED: yes` flag.
## Known limitations
- FCO contact lookup deliberately permits access to active AH names and phone numbers in any one selected vertical; each lookup is auditable by actor/vertical/time, and phone numbers must not enter logs. No bulk or all-AH-list endpoint is planned.
- One escalation per task (`task_id UNIQUE`).
- Festival-task cancellation is limited to the assigning FC before completion or prior cancellation; cancelled tasks remain visible to the assignee but the assignee cannot update them. No restore, edit, or re-assignment route is planned.
- Initial audit was source inspection only. Part 1 checks recorded above; full pytest is deferred until S1a Part 2 ends.
