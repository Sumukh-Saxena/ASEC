# FC/FCO Repository Audit

Audit date: 2026-12-12. Scope: read-only repository inspection; no implementation code changed.
Feature source of truth: `docs/fcfco/SPEC.md`. Baseline requirements relevant to preserved workflows include FR-ROS-01/02, FR-XV-02..06, FR-NOT-01..07, FR-AUT-01..06, FR-UI-02..08 and NFR-SEC-03. The feature itself is traced to the SPEC section numbers (no new SRS IDs are invented).

## Roles, assignment, and authority

- Four exact roster roles currently exist: Admin, Head, AH, Volunteer. `backend/api/matrix.py` owns the four-column FR-AUT-04 route matrix and route map; server routes are checked against it. Domain services also enforce current actor, ownership, vertical scope and recipient rules. `tests/test_api_authorization_matrix.py` checks positive/negative matrix cases and denial records. `docs/ROLE_INVENTORY.md` documents it.
- `backend/roster.py` validates case-insensitive CSV role names and `apply_roster` imports the role and vertical memberships. `person_vertical` supports multiple verticals. Migration `0016_roster_integrity.sql` CHECK constraints roles to the same four values; adding roles requires a forward migration that rebuilds the constrained SQLite person table, following `backend/db/migrations.py` and existing rebuild migrations.
- There is no general user/role management API. Roster operations are CLI/import flows; system Admin routes and Admin dashboards are technical, server-authorized surfaces. FC/FCO must not inherit them.
- Heads own vertical-scoped task/team views; AHs create and assign within their vertical, and can request cross-vertical tasks; volunteers act on their assignments. `backend/tasks.py`, `backend/team.py`, `backend/visibility.py`, and role matrix/service tests enforce this. Roster `reports_to` is independent of role names.

## Cross-vertical task workflow and history

- Proposal acceptance in `backend/review.py` creates cross-vertical tasks. A Head-authored cross-vertical task goes live directly (FR-XV-02). An AH-authored task starts PENDING, snapshots every active AH and Head of the responsible vertical into `approval_recipient`, and queues request notifications (FR-XV-03).
- `backend/approvals.py` limits reads/decisions to Admin or a current, in-scope Head/AH recipient. `decide_request` commits the single decision, task approval state, append-only history, and staged notifications atomically; unique `approval_decision.request_id` and the transaction preserve first-decision-wins (FR-XV-04..06). `backend/api/handlers.py` exposes `/approvals` routes, and `backend/api/matrix.py` enforces role access before service checks. Existing UI: `ApprovalsScreen.tsx`, `ApprovalDetailScreen.tsx`; Head/AH dashboard badges/queues use `dashboardApi.ts` and `RootNavigator.tsx`.
- Task work-status transitions and history append are in `backend/tasks.py` (`update_work_status`, `_record_history`). Approval history is in `backend/approvals.py`; task lifecycle statuses are distinct from approval state.
- Integration point: make pending AH cross-vertical requests available to active FCOs as additional decision authorities while leaving all captured target AH/Head recipients and first-decision-wins intact. Direct Head cross-vertical tasks remain direct per FR-XV-02; the SPEC describes FCO actions on eligible requests. FCO is not a required intermediary and cannot escalate to FC.
- The SPEC's formal `Escalate to FCO` mechanism is absent in current schema/API. It needs a new task-linked escalation record, reason/status/actor/time history, service authorization for involved Heads/AHs, FCO inbox/read/update operations and notifications. It must not conflate escalation status with task approval or task work status.

## Directory, announcements, notifications, and UI

- `GET /verticals` in `backend/api/handlers.py` lists vertical IDs/names to any signed-in role; it has no task-level status or Head contact projection. Existing Head overview uses scoped task summaries (`backend/dashboards.py`). `GET /team` is hierarchy/vertical-scoped, not an all-Heads directory (`backend/team.py`). `backend/visibility.py` applies NFR-SEC-03 contact rules; no existing FC/FCO organization-wide Head directory exists.
- Existing announcements are created only when a proposal is accepted (`backend/review.py`), in `announcement` with one structured vertical or AH-volunteer audience (`0018_announcement_audience.sql`). `backend/notification_delivery.py` fans accepted announcements out to recipient notifications using `backend/notification_events.py`, idempotent recipient keys and the existing push/in-app delivery behavior. There is no direct FC/FCO broadcast API, multi-vertical audience, or all-vertical target representation. Reuse the event/delivery infrastructure; likely additive audience storage and direct publication service/API.
- `app/src/roles/roleConfig.ts` maps four roles to home actions; `app/src/navigation/RootNavigator.tsx` gates screens/navigation; screens, API contracts and validators are role-specific. UI visibility supplements, but does not replace, backend route and service enforcement.

## Tests, checks, and notable risks

- Python uses pytest (`pyproject.toml`, `tests/`), Ruff and mypy. Existing focused suites include `tests/test_api_authorization_matrix.py`, `test_api_approvals.py`, `test_api_verticals.py`, `test_api_manager.py`, announcement/notification fan-out and migration tests. App uses Jest, ESLint, and TypeScript (`app/package.json`); exact commands are in `PLAN.md`.
- Risks: migration rebuilds must preserve roster rows, reporting lines, memberships and foreign keys; the route matrix's role set and exhaustive tests must grow consistently; directory contacts need a narrow explicit FC/FCO visibility exception; FCO approval must stay cross-vertical only; announcement multi/all targets need deduplicated fan-out; escalation state must remain separate from approval/task state; Admin capabilities must not widen.
