# ASEC — Introduce Festival Chief (FC) and Festival Coordinator (FCO) Roles

**Repository:** https://github.com/Sumukh-Saxena/ASEC

## 1. Objective

Introduce two new organisational roles into ASEC:

- **FC — Festival Chief**
- **FCO — Festival Coordinator**

These are organisation-wide roles with distinct permissions and responsibilities.

This is an additive feature. The existing organisational structure, roles, responsibilities, and workflows must remain intact except for the explicitly specified additions.

Treat this document as the source of truth for the feature.

---

# 2. First: Audit the Existing Codebase

Before modifying any files, inspect the repository and understand:

1. Existing role definitions and permission architecture.
2. User creation and role assignment.
3. Vertical ownership and membership.
4. Head, Assistant Head (AH), and Volunteer permissions.
5. Cross-vertical task creation and approval workflows.
6. Task status transitions and history.
7. Existing announcement and notification systems.
8. Contact information and user directory functionality.
9. Admin permissions and responsibilities.
10. Frontend navigation, screens, and backend API enforcement.

Read the relevant SRS, documentation, and source code.

Do not assume documentation and implementation are identical.

Before implementation, present:
- The existing architecture.
- Relevant files and modules.
- Current cross-vertical approval behaviour.
- Proposed integration points.
- Potential conflicts with existing permissions.
- A file-by-file implementation plan.

**Do not write or modify files until the audit and implementation plan have been presented and approved.**

---

# 3. Existing Organisational Structure — Must Remain Unchanged

The existing structure is:

Admin → Heads → Assistant Heads (AHs) → Volunteers

FC and FCO are additional organisation-wide roles. They do not replace or restructure the existing hierarchy.

The following must remain unchanged:

- Heads own and manage their respective verticals.
- AHs retain their existing responsibilities and reporting relationships.
- Volunteers retain their existing responsibilities and reporting relationships.
- Existing vertical membership remains unchanged.
- Users can continue to belong to multiple verticals.
- Existing task creation, assignment, execution, and completion workflows remain unchanged.
- Existing permissions of Heads, AHs, and Volunteers remain unchanged.
- Existing internal vertical management remains unchanged.
- Existing cross-vertical task approval rules remain intact, with the explicitly requested addition of FCO approval authority.

Do not place AHs or Volunteers under FCs or FCOs.

Do not make FCs or FCOs managers of individual verticals.

---

# 4. FC — FESTIVAL CHIEF

## 4.1 Purpose

Festival Chiefs have a deliberately limited organisation-wide overview and communication role.

Their initial responsibilities are restricted to:

1. Viewing a high-level overview of all verticals.
2. Accessing the organisation-wide Heads directory.
3. Viewing the contact numbers of all Heads.
4. Directly contacting any Head.
5. Publishing announcements to selected verticals.
6. Assigning tasks to Heads and FCOs only (see 4.6).

Do not add additional responsibilities without explicit authorisation.

## 4.2 Vertical Overview

FCs can:

- View all verticals.
- View high-level status or progress information where available.
- Identify the Head responsible for each vertical.

FCs must not have detailed access to:

- Internal task management.
- Individual volunteer activity.
- Detailed internal vertical operations.
- Internal task assignment and execution.

Their visibility is organisation-wide but high-level.

## 4.3 Heads Directory

FCs can:

- View all Heads.
- View the vertical associated with each Head.
- View Head contact numbers.
- Directly contact any Head.

All FCs have access to the same organisation-wide Heads directory.

There are no fixed FC-to-vertical assignments.

## 4.4 Announcements

FCs can publish announcements to:

- One selected vertical.
- Multiple selected verticals.
- All verticals.

Announcements must identify:
- Sender.
- Target vertical or verticals.
- Announcement content.
- Publication time.

Reuse the existing announcement and notification infrastructure.

## 4.5 FC Restrictions

FCs cannot:

- Assign tasks to anyone other than Heads and FCOs (see 4.6).
- Manage vertical task execution.
- Approve or reject cross-vertical tasks.
- Receive or handle FCO escalations.
- Override Head decisions.
- Reassign AHs or Volunteers.
- Modify vertical membership.
- Change reporting relationships.
- Access detailed internal vertical operations.
- Manage individual verticals.

Do not silently expand FC permissions into general administrative or operational authority.

## 4.6 FC Task Assignment

FCs can assign tasks to:

- Heads.
- FCOs.

and to no one else.

Rules:

- Valid assignees are active Heads and active FCOs only. FCs cannot assign tasks to AHs, Volunteers, Admins, other FCs, or themselves.
- These are festival-level tasks. They are separate from every vertical's internal task workflow and must not create, alter, or bypass vertical tasks, vertical membership, reporting relationships, or the existing task lifecycle.
- A Head or FCO who receives such a task can view it and update its status. Receiving it does not let them re-assign it to others through this mechanism.
- An FC can cancel a task they assigned while it is not yet completed, optionally giving a reason. A cancelled task can no longer be updated by the assignee, stays visible to the assignee marked as cancelled, and the cancellation is recorded and notified. FCs cannot edit or re-assign tasks.
- FCs can see only the tasks they assigned and the status of those tasks. This does not give FCs access to any internal vertical task management.
- Assigning a task does not make the FC a manager of the Head or FCO. FCs still cannot override Head decisions or manage verticals.
- Record who assigned the task, to whom, when, and every status change, using existing audit/history conventions.
- Notify the assignee on assignment and the FC on meaningful status updates, using the existing notification infrastructure and preferences.

---

# 5. FCO — FESTIVAL COORDINATOR

## 5.1 Purpose

Festival Coordinators are responsible for organisation-wide cross-vertical coordination.

Their purpose is to:

- Connect different verticals.
- Facilitate communication between verticals.
- Coordinate dependencies.
- Follow up on pending cross-vertical work.
- Resolve misunderstandings and coordination difficulties.
- Handle formal escalations from cross-vertical task workflows.
- Exercise approval authority over cross-vertical tasks.
- Publish announcements to verticals.

FCOs are not assigned fixed vertical portfolios.

Every FCO operates across the organisation.

## 5.2 Visibility and Access

FCOs can:

1. View all verticals.
2. Access relevant information needed for cross-vertical coordination.
3. View the Heads directory.
4. View the names and contact numbers of all Heads.
5. Contact any Head directly.
6. Contact relevant AHs when coordination requires it.
7. View cross-vertical task requests.
8. Track pending approvals.
9. Track accepted and rejected requests.
10. Track outstanding dependencies and delays.
11. View relevant task history when handling coordination or escalation.

Organisation-wide visibility does not grant control over internal vertical operations.

Do not expose unnecessary volunteer-level or sensitive information.

## 5.3 Cross-Vertical Coordination

FCOs can:

1. Initiate communication between two or more verticals.
2. Help verticals understand each other's requirements.
3. Follow up on pending cross-vertical responses.
4. Remind relevant people about outstanding dependencies.
5. Facilitate discussions between conflicting vertical requirements.
6. Resolve misunderstandings between Heads and AHs through coordination.
7. Monitor progress on cross-vertical dependencies.
8. Follow up on agreed coordination actions.
9. Respond to requests for coordination assistance.
10. Coordinate across any combination of verticals.

FCO involvement is not compulsory in every cross-vertical interaction.

Heads and AHs must retain the ability to communicate directly.

## 5.4 Cross-Vertical Task Approval Authority

FCOs have explicit authority to approve or reject cross-vertical tasks.

They must be able to:

- Review cross-vertical task requests.
- Approve eligible cross-vertical task requests.
- Reject eligible cross-vertical task requests.
- Record approval and rejection decisions.
- View the relevant task history.
- Ensure relevant users receive appropriate notifications.

The identity of the FCO taking the action and the time of the decision must be recorded.

### Important implementation rule

Inspect the existing AH/Head cross-vertical approval workflow before modifying it.

FCO approval authority must be integrated without accidentally removing existing Head/AH responsibilities or creating duplicate approval stages.

If the current workflow has multiple approval stages, document how FCO authority fits into them before implementation.

FCO approval authority applies to cross-vertical tasks only.

FCOs cannot approve ordinary tasks belonging entirely to one vertical.

## 5.5 Cross-Vertical Task Escalation

Add an action to the existing cross-vertical task workflow:

**`Escalate to FCO`**

This action must be available to the appropriate Heads and AHs involved in the existing cross-vertical task workflow.

When a task is escalated:

1. The escalation is associated with the original task.
2. The FCO receives the escalation.
3. The FCO can inspect the original task and its relevant history.
4. The FCO can understand the reason for escalation.
5. The FCO can contact relevant Heads and AHs.
6. The FCO can facilitate discussion and clarification.
7. The FCO can take the appropriate approval action where applicable.
8. The person raising the escalation can see its status.
9. The outcome and actions are recorded.

Use neutral status labels where consistent with the existing application:

- Escalated to FCO
- Received
- Under Review
- Coordination in Progress
- Resolved

Escalation is a formal coordination mechanism, not a complaint or disciplinary action.

**There is no escalation path from FCO to FC.**

Do not add an FC escalation workflow.

## 5.6 FCO Announcements

FCOs can publish announcements to:

- One selected vertical.
- Multiple selected verticals.
- All verticals.

Announcements must identify:
- Sender.
- Target vertical or verticals.
- Content.
- Publication time.

Reuse the existing announcement and notification infrastructure.

## 5.7 FCO Restrictions

FCOs cannot:

- Assign tasks to Heads.
- Command Heads.
- Override unrelated vertical-level decisions.
- Reassign volunteers or vertical resources.
- Modify vertical membership.
- Change Head/AH/Volunteer reporting relationships.
- Manage ordinary internal vertical tasks.
- Approve ordinary tasks belonging entirely to one vertical.
- Force a vertical to accept work outside the defined approval process.
- Become a mandatory intermediary for all communication between Heads.

FCOs have cross-vertical coordination and approval authority, not general authority over individual verticals.

## 5.8 Receiving Tasks from FC

FCOs can receive tasks assigned by an FC (see 4.6). They can view those tasks and update their status.

This does not give FCOs the ability to assign tasks to anyone. The restriction in 5.7 stands.

---

# 6. Permission Comparison

| Permission | FC — Festival Chief | FCO — Festival Coordinator |
|---|---|---|
| View all verticals | Yes, high-level | Yes |
| View all Heads | Yes | Yes |
| View Head contact numbers | Yes | Yes |
| Directly contact any Head | Yes | Yes |
| Contact relevant AHs for coordination | Not included | Yes |
| View cross-vertical requests | No | Yes |
| Track cross-vertical dependencies | No | Yes |
| Receive AH/Head escalations | No | Yes |
| Approve cross-vertical tasks | No | Yes |
| Reject cross-vertical tasks | No | Yes |
| Facilitate cross-vertical coordination | No | Yes |
| Publish announcements to verticals | Yes | Yes |
| Assign tasks to Heads | Yes (see 4.6) | No |
| Assign tasks to FCOs | Yes (see 4.6) | No |
| Assign tasks to AHs, Volunteers, Admins or FCs | No | No |
| Receive and update tasks assigned by an FC | N/A | Yes |
| Override unrelated Head decisions | No | No |
| Manage vertical membership | No | No |
| Manage internal vertical operations | No | No |
| Approve ordinary internal vertical tasks | No | No |

---

# 7. Admin Permissions

Do not confuse organisational authority with technical system administration.

Inspect the existing Admin role and distinguish:

- Organisational/operational administration.
- Technical system administration.
- User and role management.
- Backend-level permissions.

Do not automatically transfer or remove Admin permissions because FC and FCO are being introduced.

Do not grant FCs or FCOs access to:
- System configuration.
- Database operations.
- Unrestricted user management.
- Technical administrative functions.

Any change to Admin permissions requires separate authorisation.

---

# 8. Role Assignment and Backend Access Control

Implement FC and FCO using the repository's existing role and permission architecture.

Requirements:

1. Add FC and FCO as distinct roles.
2. Ensure the backend recognises both roles.
3. Enforce permissions server-side.
4. Apply frontend navigation and visibility according to permissions.
5. Prevent unauthorised direct API calls.
6. Do not rely on hiding buttons as the only access-control mechanism.
7. Preserve all existing user roles and permissions.
8. Preserve multi-vertical membership.
9. Do not assume FC or FCO membership in any individual vertical.
10. Avoid hardcoding individual FCs, FCOs, or vertical assignments.

Follow existing account-management and role-assignment conventions.

---

# 9. UI/UX Requirements

Maintain the existing ASEC design system and UI conventions.

### FC interface

Provide:
- Organisation-wide high-level vertical overview.
- Heads directory.
- Announcement publishing.
- Direct Head contact access.

### FCO interface

Provide:
- Organisation-wide vertical overview.
- Heads directory.
- Cross-vertical coordination.
- Cross-vertical task requests and approval actions.
- Escalation inbox.
- Announcement publishing.
- Direct Head and relevant AH contact access.

Do not expose inaccessible screens or actions to the wrong role.

Reuse existing components and navigation patterns.

Do not redesign unrelated screens.

---

# 10. Notifications and Auditability

Use the existing notification infrastructure.

Notify relevant users when:

- A cross-vertical task is escalated to an FCO.
- An FCO approves or rejects a cross-vertical task.
- An announcement is published to their vertical.
- An escalation receives a meaningful status update.

Respect existing notification preferences and delivery behaviour.

Record important actions using existing audit/history conventions:

- Who escalated a task.
- When it was escalated.
- The reason, if supplied.
- Which FCO handled it.
- Approval or rejection decision.
- When the decision occurred.
- Relevant status changes.
- Announcement sender and audience.

Do not introduce unnecessary sensitive information into logs.

---

# 11. Testing Requirements

Add positive and negative permission tests.

### FCO tests

Verify that an FCO can:

- View all verticals.
- View all Heads and contact numbers.
- Contact Heads through the existing communication mechanism.
- Access cross-vertical requests.
- Track dependencies.
- Receive escalations.
- Review escalated tasks.
- Approve cross-vertical tasks.
- Reject cross-vertical tasks.
- Publish announcements to one vertical.
- Publish announcements to multiple verticals.
- Publish announcements to all verticals.
- Receive tasks assigned by an FC and update their status.

Verify that an FCO cannot:

- Assign tasks to Heads.
- Modify internal vertical task assignments.
- Manage vertical membership.
- Change reporting relationships.
- Approve ordinary internal vertical tasks.
- Override unrelated Head decisions.

### FC tests

Verify that an FC can:

- View high-level overviews of all verticals.
- View all Heads and contact numbers.
- Contact any Head.
- Publish announcements to one vertical.
- Publish announcements to multiple verticals.
- Publish announcements to all verticals.
- Assign a task to a Head.
- Assign a task to an FCO.
- See the status of the tasks they assigned.
- Cancel a task they assigned that is not yet completed.

Verify that an FC cannot:

- View detailed internal task management.
- View individual volunteer activity.
- Approve or reject cross-vertical tasks.
- Receive or handle FCO escalations.
- Assign tasks to AHs, Volunteers, Admins, other FCs, or themselves.
- See tasks they did not assign.
- Cancel tasks they did not assign, or tasks already completed.
- Edit or re-assign a task.
- Modify vertical membership.
- Override Head decisions.

### Regression tests

Verify that:

- Existing Head permissions remain unchanged.
- Existing AH permissions remain unchanged.
- Existing Volunteer permissions remain unchanged.
- Existing vertical membership continues to work.
- Existing task assignment works as before.
- Existing task lifecycle works as before.
- Existing cross-vertical approval behaviour is preserved except for the explicitly added FCO approval authority.
- Existing Admin functionality remains intact.
- Existing notifications continue to work.
- Existing users are not accidentally granted FC or FCO permissions.

---

# 12. Implementation Constraints

- Do not rewrite the entire role system.
- Do not refactor unrelated modules.
- Do not add dependencies unless absolutely necessary.
- Do not invent requirement IDs.
- Do not modify the SRS without explicit approval.
- Do not change database structures without understanding existing migration conventions.
- Do not duplicate announcement or notification functionality.
- Do not introduce fixed FC/FCO vertical portfolios.
- Do not add an FC escalation workflow.
- Do not change existing role responsibilities below Heads.
- Do not add unspecified permissions.
- Prefer small, additive, testable changes.

---

# 13. Required Execution Process

Follow these phases in order.

### Phase 1 — Repository audit

Inspect the repository and report:
- Existing architecture.
- Relevant files.
- Existing role and permission implementation.
- Current cross-vertical task workflow.
- Announcement and notification implementation.
- Potential implementation risks.

Do not edit files.

### Phase 2 — Implementation plan

Provide:
- Exact files to create or modify.
- Role and permission changes.
- Database changes, if needed.
- API changes.
- UI changes.
- Approval workflow integration.
- Notification changes.
- Test plan.
- Regression risks.

Do not implement until the plan has been reviewed and approved.

### Phase 3 — Implementation

Implement the approved plan in small, controlled steps.

Keep changes restricted to the FC/FCO feature.

### Phase 4 — Verification

Run relevant:
- Unit tests.
- Integration tests.
- Type checks.
- Linting.
- Permission tests.
- Regression tests.

Report:
- What was implemented.
- Files changed.
- Tests actually executed and their results.
- Existing functionality verified.
- Known limitations.
- Requirements that could not be implemented exactly.

Never claim that a test passed unless it was actually executed.

---

# FINAL ACCEPTANCE PRINCIPLE

The implementation must introduce two distinct organisation-wide roles:

**FC — Festival Chief**

- High-level visibility across all verticals.
- Access to all Heads and their contact numbers.
- Direct communication with any Head.
- Ability to publish announcements to selected verticals.
- Ability to assign tasks to Heads and FCOs only.

**FCO — Festival Coordinator**

- Organisation-wide cross-vertical coordination.
- Access to all Heads and their contact numbers.
- Direct communication with Heads and relevant AHs.
- Monitoring cross-vertical dependencies.
- Receiving and handling formal cross-vertical task escalations.
- Authority to approve and reject cross-vertical tasks.
- Ability to publish announcements to selected verticals.

There is no escalation path from FCO to FC.

Heads retain ownership of their verticals. AHs and Volunteers retain their existing responsibilities.

Visibility does not automatically confer authority. Coordination does not automatically confer command.

Implement exactly the agreed scope. Do not invent additional permissions or responsibilities.