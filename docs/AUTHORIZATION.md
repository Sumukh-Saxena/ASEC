# Authorization and role boundaries

The backend is the authority for every protected operation. Client visibility is presentation only. Denied direct API calls must remain denied regardless of app state. The permanent requirement IDs and baseline matrix are in [SRS §3.9](SRS.md); the approved FC/FCO extension is in [DECISIONS.md](DECISIONS.md), and the detailed FC/FCO behavior remains in [fcfco/SPEC.md](fcfco/SPEC.md).

## Roles

| Role | Scope and authority |
|---|---|
| Admin | Festival-wide technical administration and the explicitly allowed system operations. |
| Head | Own vertical(s): task management, AH management, announcements, approvals and vertical oversight. A Head may have more than one vertical. |
| AH | Own vertical(s): volunteer management, volunteer task assignment and eligible cross-vertical requests. |
| Volunteer | Their own assignments, claims, agreements, work status, leave requests and profile steps. No decision authority. |
| FC | Organisation-wide high-level overview, Heads directory, selected-vertical announcements and festival-level tasks to Heads/FCOs. No internal vertical management or cross-vertical approval authority. |
| FCO | Organisation-wide cross-vertical coordination, eligible request decisions and escalations, announcements, and receipt of FC tasks. No ordinary internal vertical management. |

Reviewer is not a role: it is the eligible AH or Head who sent the proposal source message. FC and FCO have no vertical membership or reporting line.

## Task and approval boundaries

- A proposal becomes a task only after human review and backend validation.
- Volunteers may accept or deny explicit assignments, claim open tasks, and update their own work status. A reaction or silence is never acceptance.
- Heads and AHs act within their vertical scope, subject to the SRS and approved CR1–CR4 refinements.
- Cross-vertical requests use the SRS approval lifecycle. AH requests remain pending until an eligible target-vertical approver or FCO decides. The first valid decision wins; FCO denied-request override is audited.
- FC festival-level tasks are assignable only to Heads and FCOs. FCO-created internal tasks follow the explicit SRS exception; their vertical Heads are notified and cannot edit, reassign or cancel them.
- UI visibility never grants authority. Route allowlists, actor identity, vertical membership, ownership and state are checked by the backend.

## Data visibility

Team views are vertical-scoped. Cross-vertical and organisation-wide views expose only fields required for their approved purpose. FC/FCO directory and coordination exceptions are explicit and audited where required. No role receives access to unrelated volunteer or internal task details by implication.\n