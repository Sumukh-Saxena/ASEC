# Manual task creation

Status: implemented 2026-12-05. Authority: owner decision 2026-12-04 (recorded
for this slice; `docs/DECISIONS.md` and `docs/SRS.md` are not edited by this
change). Traceability: FR-TSK-01, FR-REV-05/06 (reused gates), FR-AUT-01/05/06,
FR-NOT-02, NFR-CON-02, NFR-SEC-01.

## 1. What changed

An AH or Head may create a task directly, without a source message or a
generated proposal, and get exactly the same task row, approval flow, history
and staged notifications as accepting a proposal would have produced.

The backend stays the sole authority:

* the caller is authorized against the current roster (`AH` or `Head`), and must
  belong to the task's source vertical;
* every refusal is recorded in `authorization_denial` before the 403;
* AI is not involved at all;
* no route bypasses the shared validation or notification writer.

## 2. Data model (migration 0027)

`0027_manual_tasks.sql` rebuilds `task` inside its own atomic window with foreign
keys off (`backend/db/migrations.py`), then runs `PRAGMA foreign_key_check`
before commit.

| Column | Proposal-born task | Manual task |
|---|---|---|
| `proposal_id` | the source proposal, still `UNIQUE` | `NULL` |
| `origin` | `'PROPOSAL'` | `'MANUAL'` |

`CHECK ((origin = 'PROPOSAL') = (proposal_id IS NOT NULL))` keeps the two states
mutually exclusive. Every existing `task` CHECK is preserved; the six child
tables are copied untouched. `task_assignee` and its partial unique index are
not rebuilt.

## 3. One materializer

`backend/review.py::_materialize_task` is the only writer of a task and its
children. It now receives `proposal_id`, `origin`, `source_vertical_id`,
`creator_id` and `creation_reason` explicitly instead of deriving them from a
proposal row:

* `accept_proposal` passes `proposal_id`, `'PROPOSAL'`, the proposal source
  vertical, the reviewer/sender as creator, and reason `PROPOSAL_ACCEPTED`;
* `create_task` passes `None`, `'MANUAL'`, the requested source vertical, the
  acting AH/Head as creator, and reason `MANUAL_CREATED`.

Consequences that are pinned by tests:

* the creator on a manual task is the AH/Head who created it (not a sender);
* an AH cross-vertical task opens one `approval_request` whose `requested_by`
  is the creator, and the request recipients are the active AH/Head of the
  responsible vertical, excluding the creator;
* a Head cross-vertical task is direct (`NOT_REQUIRED`) and notifies the
  responsible vertical's active Heads;
* the same `TASK_ASSIGNED`, `OPEN_TASK_AVAILABLE`, `CROSS_VERTICAL_REQUEST`,
  `HEAD_CROSS_VERTICAL_TASK` and later lifecycle notifications are staged in
  both paths, with the same dedupe keys;
* later lifecycle events (agreement, status, edit, reassign, cancel, approval
  decision) reach the creator on both paths.

## 4. API

`POST /tasks` (route operation `TASK_CREATE`, matrix rows
`CREATE_TASK_OWN_VERTICAL` and `RAISE_CROSS_VERTICAL`). The FR-AUT-04 table is
unchanged: 12 rows, 48 cells. The route is narrower than the matrix ceiling and
admits only `Head` and `AH`; Admin keeps the accept-time "Yes" cell.

Body (`extra="forbid"`):

| Field | Required | Notes |
|---|---|---|
| `source_vertical_id` | yes | the actor must be a current member |
| `assignment_mode` | yes | `EXPLICIT` or `OPEN` |
| `description` | yes | non-blank |
| `task_type` | no | `INTERNAL` (default) or `CROSS_VERTICAL` |
| `assignee_person_ids` | no | `EXPLICIT` needs at least one, unique, active, in the pool vertical |
| `people_needed` | no | positive for an `OPEN` task |
| `people_needed_unlimited` | no | exactly one capacity encoding |
| `responsible_vertical_id` | cross-vertical | different from the source vertical |
| `affected_vertical_ids` | no | existing verticals, de-duplicated |
| `attributes` | no | key/value strings, unique keys |
| `request_message` | no | shown on the approval request |

The success response is `201` with `{"task": <task payload>, "approval_state":
"NOT_REQUIRED" | "PENDING"}`. The task payload adds `proposal_id` and `origin`.
Because a pending approval hides the task from ordinary reads (FR-TSK-11), the
create response uses a creator-scoped read of the row just written.

Mutating requests honour the owner-A2 `Idempotency-Key` header; a replay returns
the stored 201 body, and the same key with a different body is `422
IDEMPOTENCY_KEY_REUSED`.

### Error mapping

| Condition | Status | Code |
|---|---|---|
| volunteer, or a role other than AH/Head | 403 | `FORBIDDEN` (`NOT_ROLE`) |
| AH/Head outside the source vertical | 403 | `FORBIDDEN` (`NOT_VERTICAL`) |
| inactive caller | 403 | `FORBIDDEN` (`INACTIVE`) |
| blank/contradictory/invalid draft | 422 | `INVALID_REQUEST` |
| AH cross-vertical with no approvers | 409 | `CONFLICT` (`NO_APPROVAL_RECIPIENTS`) |

The service converts the shared acceptance-gate refusals to `InvalidEditError`
so the API's validation vocabulary is uniform; `NO_APPROVAL_RECIPIENTS` remains
a conflict because it describes the target vertical's state, not the request.

## 5. Read surfaces

A manual task is an ordinary task after creation. It appears in `/tasks`, the
role dashboards (`created_tasks` for its creator), approval queues, claim and
status flows, and the masked `tasks` export with `origin = 'MANUAL'` and
`proposal_id = null`. `backend/demo.py` uses a `LEFT JOIN` to the proposal so a
manual row can never disappear from the demo's consistency counts.

## 6. Explicit non-goals

* No voice, incident/emergency or other Post-MVP flow.
* No new role strings, roles or matrix cells.
* No change to `docs/SRS.md` or `docs/DECISIONS.md`; the SRS text proposal is
  reported in the session report instead.
* No AI call and no write from a model; the creator is the authenticated human.

## 7. Companion reporting-line change (same session)

The same owner decision added `GET /me/manager` and NFR-SEC-03 exception (d).
It is a separate route surface: manual task creation does not depend on it and
the manager payload carries no task data. See `docs/REPORTING_LINE.md` and
`docs/ROLE_INVENTORY.md`. The matrix is still exactly 12 rows and 48 cells; the
new route is the non-matrix operation `ME_MANAGER`, available to every role.
