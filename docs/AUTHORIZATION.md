# Authorization and role boundaries

The backend is the authority for every protected operation. Client visibility is presentation only. Denied direct API calls must remain denied regardless of app state. The permanent requirement IDs and baseline matrix are in [SRS §3.9](SRS.md); the approved FC/FCO extension is in [DECISIONS.md](DECISIONS.md), and the detailed FC/FCO behavior remains in [fcfco/SPEC.md](fcfco/SPEC.md).

## Roles

| Role | Scope and authority |
|---|---|
| Admin | Festival-wide technical administration and the explicitly allowed system operations. |
| Head | Own vertical(s): task management, AH management, announcements, approvals and vertical oversight. A Head may have more than one vertical. |
| AH | Own vertical(s): volunteer management, volunteer task assignment and eligible cross-vertical requests. |
| Volunteer | Their own assignments, claims, agreements, work status, leave requests and profile steps. No decision authority. |
| FC | Organization directory and read-only person-task views, selected-vertical announcements, and assignment to active Heads and FCOs. May cancel their own unfinished festival work. |
| FCO | Organization directory, direct assignment to active Heads, AHs and volunteers, open work for eligible volunteers, full management of their own tasks, and scoped oversight of assigned and delegated work. FCO may decide explicitly escalated requests and exceptionally override an escalated denial. |

Reviewer is not a role: it is the eligible AH or Head who sent the proposal source message. FC and FCO have no vertical membership or reporting line.

## Task and approval boundaries

- A proposal becomes a task only after human review and backend validation.
- Volunteers may accept or deny explicit assignments, claim open tasks, and update their own work status. A reaction or silence is never acceptance.
- Heads and AHs act within their vertical scope, subject to the SRS and approved CR1–CR4 refinements.
- Eligible receiving Heads and AHs make ordinary cross-vertical decisions, alongside the existing Admin override scope. The first valid decision wins. An FCO can intervene after explicit escalation, and an override of a denial requires a reason and an audit record.
- FC festival-level tasks are assignable only to Heads and FCOs. FCO-created internal tasks follow the explicit SRS exception; their vertical Heads are notified and cannot edit, reassign or cancel them.
- UI visibility never grants authority. Route allowlists, actor identity, vertical membership, ownership and state are checked by the backend.

## Data visibility

Team views are vertical-scoped. Cross-vertical and organisation-wide views expose only fields required for their approved purpose. FC/FCO directory and coordination exceptions are explicit and audited where required. Access to volunteer and internal task details requires a matching role and scope.
### Delegation and escalation

Accepted unfinished assignments can be delegated under FR-TSK-19 to eligible downstream roster members. The backend checks the responsible vertical, reports-to relationship for AHs, status, lineage and duplicate assignments in the write transaction. In-app work completion is per assignment. Ordinary cross-vertical decisions belong to receiving leaders and the existing Admin override scope. FCO decision authority begins with an explicit escalation. A Head assigned work created by an FCO may delegate that responsibility and view its progress.
