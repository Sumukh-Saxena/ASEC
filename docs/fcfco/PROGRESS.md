# FC/FCO Progress
PLAN_APPROVED: yes
Branch: feat/fc-fco
Status: S2a — implementation complete; full checks pending
## Commands
- S2a focused (final): `.venv\Scripts\python.exe -m pytest tests\test_api_fcfco_approvals.py tests\test_approval_service.py tests\test_api_approvals.py tests\test_notification_rendering.py tests\test_api_authorization_matrix.py tests\test_api_route_coverage.py tests\test_task_service.py tests\test_manual_tasks.py tests\test_review_service.py` -> 391 passed in 60.83s.
- S2a focused (earlier, one `-q` only): same selected modules minus the three assignee/claim modules -> reached 100% with no failures before the route-coverage contract update.
- S1a Part 2 final: `.venv\Scripts\python.exe -m pytest -q` -> exit 0, reached 100% with no failures (quiet mode suppressed count); `.venv\Scripts\ruff.exe check .` -> All checks passed; `.venv\Scripts\mypy.exe` -> Success, no issues found in 55 source files; `.venv\Scripts\python.exe -m backend openapi --check` -> openapi: up to date.
- S1b final: `.venv\Scripts\python.exe -m pytest -q` -> exit 0, reached 100% with no failures (quiet mode suppressed count); `.venv\Scripts\ruff.exe check .` -> All checks passed; `.venv\Scripts\mypy.exe` -> Success, no issues found in 55 source files; `.venv\Scripts\python.exe -m backend openapi --check` -> openapi: up to date.
- S1b focused regressions: `& .venv\Scripts\python.exe -m pytest (Get-ChildItem tests -File -Filter 'test_*migration*.py' | ForEach-Object FullName) tests\test_push_endpoints.py tests\test_api_routes.py tests\test_runtime_guards.py tests\test_api_fcfco_directory.py -q -ra` -> reached 100%, no failures; `.venv\Scripts\python.exe -m pytest tests\test_api_fcfco_directory.py tests\test_migrations_fcfco_ah_contact_lookups.py tests\test_api_authorization_matrix.py tests\test_api_route_coverage.py tests\test_api_verticals.py tests\test_api_manager.py tests\test_api_visibility.py -q -ra` -> reached 100%, no failures.
- S1a Part 2 focused: `.venv\Scripts\python.exe -m pytest tests\test_approval_service.py tests\test_proposal_service.py tests\test_review_service.py tests\test_task_service.py tests\test_team_api.py tests\test_api_visibility.py tests\test_system_control.py tests\test_api_authorization_matrix.py -k "fc_fco or role_eligibility_vocabulary or unsupported_sender_role" -q` -> 27 passed.
- S1a Part 2 matrix: `.venv\Scripts\python.exe -m pytest tests\test_api_authorization_matrix.py -k fc_fco_are_limited -q` -> 2 passed after matrix change (the same test first failed for both roles before implementation).
- Baseline repair check: `& .venv\Scripts\python.exe -m pytest (Get-ChildItem tests -File -Filter 'test_*migration*.py' | ForEach-Object FullName) tests\test_push_endpoints.py` -> 527 passed in 113.79s. `tests\test_migrations_*.py` wildcard attempt -> no tests ran (PowerShell wildcard not expanded for Python CLI); superseded by successful command.
- test: `.venv\Scripts\python.exe -m pytest -q` at end of every backend slice | lint: `.venv\Scripts\ruff.exe check .` | typecheck: `.venv\Scripts\mypy.exe` (app commands in PLAN.md)
- Baseline after S1a Part 1, rerun before S1b implementation: `.venv\Scripts\python.exe -m pytest -q` -> 6 failures, all expected S1b RED contracts and none caused by 0031: `test_fc_fco_without_verticals_can_read_high_level_overview_and_heads` (FC/FCO cases; routes absent), `test_fco_ah_contact_lookup_is_single_vertical_audited_and_phone_free_in_log` (route absent), `test_fc_and_existing_roles_are_denied_fc_fco_only_reads` (route absent), `test_fco_ah_contact_route_rejects_missing_or_multiple_vertical_ids` (route absent), `test_0032_creates_phone_free_ah_lookup_access_log` (migration absent). No 0031 repair required. Earlier initial run after Part 1 had 14 failures and 11 errors, addressed in the compatibility repair checked by 527 migration/push tests below.
- S1a Part 1: `.venv\Scripts\python.exe -m pytest tests\test_migrations_fcfco_roles.py tests\test_roster.py` -> 52 passed in 12.89s; `.venv\Scripts\ruff.exe check .` -> All checks passed; `.venv\Scripts\mypy.exe` -> Success, no issues found in 55 source files; `git diff --check` -> exit 0 (trailing blank line in PROGRESS fixed before commit).
## Slices
- [x] S1a role model, default-deny allowlist, task ineligibility — done; Part 1 `9d5dbba`; Part 2 `e2afc7d`/`7a3f9e6`; full pytest exit 0, Ruff/mypy/OpenAPI green
- [x] S1b overview, Heads directory and auditable AH lookup — done; migration `891a4f1`, routes/models `e7b2442`, checks/regressions `1184cdf`/`86d84cd`/`920e622`; full pytest, Ruff, mypy, OpenAPI green
- [ ] S2a FCO approval authority — plan amended
- [ ] S2b tracking read model and in-app nudges — plan amended
- [ ] S2c FC festival-task assignment — plan amended
- [ ] S3 announcement audience, feed, sent view and fan-out — plan amended
- [ ] S4a escalation record, eligibility and read APIs — plan amended
- [ ] S4b escalation lifecycle and notifications — plan amended; last backend slice
- [ ] S5a role foundation/API contracts — after backend
- [ ] S5b overview, directory, announcements and FC task assignment UI — after backend
- [ ] S5c FCO coordination, approval and escalation UI — after backend
## Current slice
S2a backend FCO cross-vertical approval authority.
## In-flight
S2a implementation is in place: FCO is an added branch beside Admin in `backend/approvals.py` for PENDING cross-vertical requests only; approval routes carry an explicit FCO grant in `backend/api/matrix.py` without touching the twelve FR-AUT-04 rows; FCO decisions stage `CROSS_VERTICAL_DECISION` to the requester and the `approval_recipient` snapshot, and rendering names the deciding FCO. Focused tests cover positive list/read/decide, first-decision-wins both directions, same-vertical/ordinary denial, FC/Volunteer denial, separate FCO/Head/AH/Admin pending views, notification fan-out/naming, and FC/FCO assignee refusals (manual creation, claim, reassign, proposal acceptance). Next: full pytest, Ruff, mypy, OpenAPI for S2a.
- Legacy invalid-role proof: `tests/test_migrations_roster_integrity.py` (lines 206-207) still inserts `admin`, `VOLUNTEER`, `Coordinator`, `Moderator` on a fully migrated database and expects `sqlite3.IntegrityError` matching `person_role_known`; 0031's widened CHECK admits only Admin/Head/AH/Volunteer/FC/FCO, so `Coordinator`/`Moderator` still fail. `tests/test_migrations_fcfco_roles.py` additionally proves invalid insert and update both raise.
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
## Deviations / open questions for the human
- `backend/__main__.py` is an operator CLI with no roster-actor role gate, so a refusal test per actor role is inapplicable there; its test covers FC/FCO role display. Dependency/delay reporting remains limited by absent explicit dependency edges and due dates.
- S1a implementation is authorized by the human-set `PLAN_APPROVED: yes` flag.
## Known limitations
- FCO contact lookup deliberately permits access to active AH names and phone numbers in any one selected vertical; each lookup is auditable by actor/vertical/time, and phone numbers must not enter logs. No bulk or all-AH-list endpoint is planned.
- Festival-task cancellation is limited to the assigning FC before completion or prior cancellation; cancelled tasks remain visible to the assignee but the assignee cannot update them. No restore, edit, or re-assignment route is planned.
- Initial audit was source inspection only. Part 1 checks recorded above; full pytest is deferred until S1a Part 2 ends.
