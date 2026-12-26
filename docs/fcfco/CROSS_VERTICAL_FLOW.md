# Cross-vertical work and explicit escalation

SRS FR-XV-01 through FR-XV-07 govern this flow. Task creation, the approval decision, assignment agreement and work progress are independent state changes.

| Creator | Work | Initial state | Decision authority |
|---|---|---|---|
| Head | Authorized cross-vertical task | Live immediately. The responsible Head is notified. | Prior approval is not required. The eligible receiving Head can decline before any assignee accepts. |
| AH | Cross-vertical request | Pending. No assignee can work or delegate it while pending. | Eligible receiving Heads and AHs, with the existing Admin scope. FCO may intervene after explicit escalation. |
| FCO | Selected-vertical internal task | Live, subject to explicit agreement or open claiming | The selected vertical supplies legitimate context. |
| FC | Festival-wide assignment | Live with explicit agreement to be recorded | The assignee is an active Head or FCO and uses the canonical work lifecycle. |

## Ordinary approval

1. The backend writes the task, request and receiving-leader recipients in one transaction.
2. The request notification goes to eligible active receiving Heads and AHs. Ordinary requests do not notify FCOs. FCOs can inspect coordination tracking in read-only form.
3. The first valid decision commits atomically. Later competing decisions preserve the committed result. App submission retries with the same mutation key replay the successful response.
4. On approval, assignees or eligible open-task volunteers gain access and the requester receives the decision. Denial keeps the task closed, preserves its history and informs the requester.

Declining an unaccepted Head-created task cancels unfinished work and notifies the creator. A new request, denial, decline, age threshold or delay never automatically creates an FCO escalation. Displaying a stale request and sending an explicit nudge do not convey decision authority.

## Explicit FCO escalation

An involved Head or AH selects **Escalate to FCO** on eligible cross-vertical work and supplies a title and context. The escalation refers to the original task and request where applicable. The backend records the trigger and stages a receipt for each eligible FCO. Later actions append history.

The escalation moves through **Escalated to FCO**, **Received**, **Under review**, **Coordination in progress** and **Resolved**. An FCO can decide a still-pending escalated request through the approval screen. An FCO may exceptionally change a denied escalated request to approved, with a required reason and an audit record. The original denial remains in task history. An ordinary decision made before the FCO reaches a pending request retains its first-decision outcome. There is no FCO-to-FC escalation route.

Only approved or approval-exempt active work can be accepted, started, completed or delegated. Delegation stays within the responsible vertical or the relevant unscoped festival assignment lineage. The explicit task creator and downstream assignees retain their separate accountability.
