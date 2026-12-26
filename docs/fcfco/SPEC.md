# Festival Chief and Festival Coordinator

This is the implementation reference for the FC and FCO roles in SRS FR-PM-09, FR-TSK-17 through FR-TSK-19, FR-UI-09 through FR-UI-12 and FR-XV-07. Both roles are organization-wide. Their roster rows carry no synthetic vertical membership, manager or fixed portfolio. The backend decides every authorized operation.

## FC responsibilities

The FC sees the organization-wide vertical overview, reporting directory and authorized person-task views. The FC can publish announcements to selected verticals or the entire festival, assign festival work to active Heads and FCOs, see the progress of tasks they create, and cancel their own unfinished festival assignments. The FC has no cross-vertical approval or FCO escalation authority.

## FCO responsibilities

The FCO sees the organization-wide overview, complete reporting directory, cross-vertical coordination views and explicit escalations. The FCO may publish targeted announcements and send explicit coordination nudges. The FCO may create and manage their own selected-vertical tasks, assign to active Heads, AHs and volunteers of the selected vertical, or create open work for eligible volunteers. Heads receive an appropriate new-task notice and retain read-only coordination visibility and action on their own assignments.

The FCO can accept, execute or delegate tasks assigned by an FC. The FCO may intervene in explicitly escalated approvals only. Ordinary coordination information includes age, responsible vertical, decision status and aggregate progress. FCOs do not acquire Admin access to system internals, data exports, roster management or model and pipeline controls.

## Canonical tasks and authority

| Actor | Direct assignment | Delegation of accepted work | Editing, reassignment and cancellation |
|---|---|---|---|
| FC | Active Heads and FCOs | Eligible Heads and FCOs | May cancel own unfinished festival work |
| FCO | Active Heads, AHs and volunteers in selected vertical, or eligible open volunteer work | Eligible Heads, AHs and volunteers within responsibility scope | Own authorized unfinished work, with version checks for edits and reassignment |
| Head | Authorized AHs and volunteers, with the existing Head cross-vertical rules | Eligible AHs or volunteers in assignment scope | Own work and authorized responsible-vertical work. FCO-created work remains creator-managed. |
| AH | Directly reporting volunteers in the selected vertical. Cross-vertical requests follow approval rules. | Directly reporting volunteers in assignment scope | Own authorized tasks |
| Volunteer | No assignment authority | No delegation authority | Own agreement and work status |
| Admin | Existing server-authorized administrative scope | Administrative recovery in supported routes | Existing authorized override scope |

Every work item has one task ID. Direct and delegated assignments each record independent agreement and progress. The delegation chain records the creator, root assignment, previous assignment when applicable, delegator, recipient and relevant vertical. Completed downstream work updates progress visible to responsible upstream people. Upstream leaders explicitly complete their own responsibility. Agreement, status, cancellation, reassignment and notifications are server-managed and audited.

Migration 0053 moves legacy festival tasks to the canonical model. Existing vertical-task IDs are retained. Legacy festival task IDs move above the maximum existing canonical ID. Source records, assignees, history and the exact notification event associations are migrated together. The previous festival HTTP surface uses the canonical creation and lifecycle services.

## Directory and calling

The organization directory lets FCs and FCOs choose a vertical and drill through its Head, AH and volunteer reporting hierarchy. Heads browse their own verticals and AHs browse their direct volunteer reports. A multi-vertical member appears in each applicable reporting branch. Selecting a person shows their assigned tasks before their reports. The circular phone action opens the native dialer with the authorized saved E.164 number. A missing or invalid number displays “No number yet”.

## Cross-vertical work

Receiving Heads and AHs decide ordinary pending requests on a first-valid-decision basis. An authorized involved person can explicitly escalate eligible work to FCOs. A denied request can be overridden once explicitly escalated and with a recorded reason. There is no escalation to the FC. See [Cross-vertical flow](CROSS_VERTICAL_FLOW.md).

FC and FCO announcements and assignment progress use the same operational notification settings and keep their existing audiences. The user must explicitly accept and complete assignments in the app. AI remains dormant.

## Verification

Verify ordinary and expressly escalated decisions, roles and scopes, canonical task migration, hierarchical accountability, notification recipients, organization traversal and the physical dialer. Use the isolated [synthetic rehearsal](../TESTING.md) for the app and check the permanent requirement IDs in the [SRS](../SRS.md).
