# Role inventory (MVP)

Status: reference document, 2026-12-05. Authority: `docs/SRS.md` (FR-AUT-04,
§3.9) and `docs/DECISIONS.md`; this file restates the implemented inventory and
adds no requirement.

## 1. The four roster roles

`person.role` is one of four exact strings (migration 0016's CHECK):

| Role | Position in the reporting line | Vertical scope |
|---|---|---|
| `Admin` | no `reports_to` edge in the MVP roster | all verticals; reads every dashboard |
| `Head` | may report to another Head or have no manager | their vertical(s) |
| `AH` | normally reports to a Head | the vertical(s) they belong to |
| `Volunteer` | normally reports to an AH | their vertical |

The hierarchy is the roster's `reports_to` column (FR-ROS-01), not a role
chain: the code never infers an edge from role names. `direct_manager` reads
exactly that column.

## 2. FR-AUT-04 matrix

The matrix is exactly 12 operations x 4 roles (48 cells), in
`backend/api/matrix.py`. Its wording is the SRS table; the code normalises each
cell to `YES`, `OWN`, `SCOPE`, `OVERRIDE` or `NO`.

| Operation | Admin | Head | AH | Volunteer |
|---|---|---|---|---|
| Review own proposal | Override | Yes | Yes | — |
| Decide proposal | Override | Own | Own | — |
| Create task in own vertical | Yes | Yes | Yes | — |
| Raise cross-vertical task | Yes | Directly | By approval | — |
| Decide cross-vertical request | Yes | Target vertical | Target vertical | — |
| Manage task | Yes | Created/responsible | Created | — |
| Claim open task | — | — | — | Own vertical |
| Assignment action | Override (O7-3/O7-5) | Own | Own | Own |
| See progress | All | Own vertical | Created + reports | Own tasks |
| Push announcements | — | Own vertical | Volunteers under them | — |
| View internals | Yes | — | — | — |
| Change roster | Yes | — | — | — |

Route operations may narrow a matrix row for their own surface, never widen it.
`TASK_CREATE` (`POST /tasks`, owner decision 2026-12-04) is narrower than its
two matrix rows: only `Head` and `AH` are admitted, and the actor must belong to
the task's source vertical.

## 3. Non-matrix route operations

These are authenticated surfaces that the SRS matrix does not describe. They
keep explicit role sets in `NON_MATRIX_ROUTE_OPERATIONS`:

| Operation | Roles |
|---|---|
| `ME`, `ME_MANAGER` | all four; own identity / own direct manager |
| `AUTH_LOGOUT` | all four; own session |
| `NOTIFICATION_LIST`, `NOTIFICATION_READ` | all four; own notifications |
| `PUSH_ENDPOINT_REGISTER`, `PUSH_ENDPOINT_DEACTIVATE` | all four; own devices |
| `ADMIN_SYSTEM`, `ADMIN_SYSTEM_PAUSE`, `ADMIN_SYSTEM_RESUME` | `Admin` |
| `HEALTH`, `AUTH_OTP`, `AUTH_VERIFY` | public |

`GET /me/manager` is `ME_MANAGER`: any signed-in person, role-agnostic. It
returns the `reports_to` person only while active, with contact details under
NFR-SEC-03 exception (d).

## 4. Personal-data visibility

`backend/visibility.py` implements NFR-SEC-03:

| Caller | Sees contact details for |
|---|---|
| `Admin` | everyone |
| `Head` | everyone in their vertical(s) |
| `AH` | the volunteers who report to them |
| `Volunteer` | self, plus their direct manager under exception (d) |

Exceptions are applied at payload construction, never by widening
`can_view_person`: (a) a task creator sees its assignees, (b) a reviewer sees
the proposal bucket's messages, (c) an approver sees the task description and
requester's note, and (d) a person sees their direct manager's contact details.
