# Role inventory (current)

Status: reference document, updated 2026-12-22. Authority: `docs/SRS.md`
(FR-AUT-04, §2.3, §3.9), `docs/DECISIONS.md` §E, `docs/fcfco/SPEC.md` and
`docs/CHANGE_REQUESTS.md`; this file restates the implemented inventory and
adds no requirement.

## 1. The six roster roles

`person.role` is one of six exact strings: migration 0016's CHECK covered
`Admin`, `Head`, `AH`, `Volunteer`; migration 0031 widened it (owner decision
2026-12-12) to add `FC` and `FCO`. The migration also enforces that `FC` and
`FCO` rows have `reports_to IS NULL`.

| Role | Position in the reporting line | Vertical scope |
|---|---|---|
| `Admin` | no `reports_to` edge in the MVP roster | all verticals; reads every dashboard |
| `Head` | may report to another Head or have no manager | their vertical(s) |
| `AH` | normally reports to a Head | the vertical(s) they belong to |
| `Volunteer` | normally reports to an AH | their vertical |
| `FC` (Festival Chief) | no manager (`reports_to` NULL) | organisation-wide; no vertical ownership |
| `FCO` (Festival Coordinator) | no manager (`reports_to` NULL) | organisation-wide; no vertical ownership |

The hierarchy is the roster's `reports_to` column (FR-ROS-01), not a role
chain: the code never infers an edge from role names. `direct_manager` reads
exactly that column. FC and FCO are additive organisation-wide roles and do
not place AHs or Volunteers under them.

## 2. FR-AUT-04 matrix

The matrix remains exactly 12 operations x 4 roles (48 cells), in
`backend/api/matrix.py`. Its wording is the SRS table; the code normalises each
cell to `YES`, `OWN`, `SCOPE`, `OVERRIDE` or `NO`. The FC/FCO extension does not
change any matrix cell.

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
the task's source vertical. `TASK_DECLINE` is `Head` only. `APPROVAL_LIST`,
`APPROVAL_READ` and `APPROVAL_DECIDE` add `FCO` as an additional decider for
pending cross-vertical requests without changing the target-vertical recipients
or first-decision-wins rule. FC and FCO are not admitted to the matrix-derived
task, proposal, dashboard or internals operations.

## 3. Non-matrix route operations

These are authenticated surfaces that the SRS four-column matrix does not
describe. They keep explicit role sets in `NON_MATRIX_ROUTE_OPERATIONS` and are
default-deny for any role not listed.

| Operation | Roles |
|---|---|
| `HEALTH`, `READINESS`, `AUTH_OTP`, `AUTH_VERIFY`, `PRIVACY_NOTICE` | public |
| `AUTH_LOGOUT`, `ME`, `ME_MANAGER`, `ME_CONSENT_READ`, `ME_CONSENT_ACCEPT`, `VERTICAL_LIST`, `FESTIVAL_ANNOUNCEMENT_FEED`, `NOTIFICATION_LIST`, `NOTIFICATION_READ`, `PUSH_ENDPOINT_REGISTER`, `PUSH_ENDPOINT_DEACTIVATE` | all six signed-in roles; own session/identity/consent/notifications/devices, or shared picker/audience feed |
| `ADMIN_SYSTEM`, `ADMIN_SYSTEM_PAUSE`, `ADMIN_SYSTEM_RESUME`, `ADMIN_OTP_DELIVERIES` | `Admin` |
| `TEAM_READ`, `TEAM_MEMBERS_READ`, `TEAM_PERSON_TASKS_READ`, `VERTICAL_AH_LIST` | `Head`, `AH` |
| `VERTICAL_HEAD_LIST` | `Head` |
| `FESTIVAL_OVERVIEW`, `FESTIVAL_HEADS_DIRECTORY`, `FESTIVAL_ANNOUNCEMENT_PUBLISH`, `FESTIVAL_ANNOUNCEMENT_SENT` | `FC`, `FCO` |
| `FESTIVAL_TASK_CREATE`, `FESTIVAL_TASK_ASSIGNEES`, `FESTIVAL_TASK_LIST_ASSIGNED_BY`, `FESTIVAL_TASK_CANCEL` | `FC` |
| `FESTIVAL_TASK_LIST_ASSIGNED_TO`, `FESTIVAL_TASK_STATUS` | `Head`, `FCO` |
| `COORDINATION_ESCALATION_RAISE` | `Head`, `AH` |
| `COORDINATION_ESCALATION_READ` | `Head`, `AH`, `FCO` |
| `AH_CONTACT_LOOKUP`, `COORDINATION_TRACKING`, `COORDINATION_TASK_READ`, `COORDINATION_NUDGE`, `COORDINATION_ESCALATION_LIST`, `COORDINATION_ESCALATION_STATUS`, `COORDINATION_ESCALATION_ACTION`, `APPROVAL_OVERRIDE` | `FCO` |

`GET /me/manager` is `ME_MANAGER`: any signed-in person, role-agnostic. It
returns the `reports_to` person only while active, with contact details under
NFR-SEC-03 exception (d). FC/FCO rows have no manager and receive no manager
payload.

CR1–CR4 (`docs/CHANGE_REQUESTS.md`) added the non-matrix `VERTICAL_AH_LIST`,
`VERTICAL_HEAD_LIST` and `TEAM_PERSON_TASKS_READ` routes and narrowed
cross-vertical task creation to active AHs of the responsible vertical; the
matrix cells are unchanged.

## 4. Personal-data visibility

`backend/visibility.py` implements NFR-SEC-03:

| Caller | Sees contact details for |
|---|---|
| `Admin` | everyone |
| `Head` | everyone in their vertical(s) |
| `AH` | the volunteers who report to them |
| `Volunteer` | self, plus their direct manager under exception (d) |
| `FC` | self, plus active Heads through the organisation-wide Heads directory (`festival_contact_fields`) |
| `FCO` | self, plus active Heads through the Heads directory and active AHs in one selected vertical through `AH_CONTACT_LOOKUP` (`festival_contact_fields`) |

Exceptions are applied at payload construction, never by widening
`can_view_person`: (a) a task creator sees its assignees, (b) a reviewer sees
the proposal bucket's messages, (c) an approver sees the task description and
requester's note, (d) a person sees their direct manager's contact details,
and (e) FC/FCO see the directory contacts above. `can_view_person` itself
returns `False` for FC and FCO, so no legacy task/person read widens through
them. Each FCO `AH_CONTACT_LOOKUP` access is recorded in
`fco_ah_contact_lookup` (actor, selected vertical, time; no phone numbers) for
auditability.
