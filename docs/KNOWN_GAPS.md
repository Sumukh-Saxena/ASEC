# Known gaps and verification boundaries

This list describes current limitations or evidence still needed. It does not treat old planning findings as current defects. Requirement status is governed by [SRS.md](SRS.md); accepted design decisions are in [DECISIONS.md](DECISIONS.md).

## Current limitations

- Reaction polling is deferred (FR-ING-07); reactions remain evidence and never acceptance.
- Discord message edits, deletions and attachments are Post-MVP (FR-ING-11/12).
- Delivery is at-least-once. A crash after provider send and before state update can cause a duplicate send after claim lease expiry. Run one delivery process per database.
- API idempotency stores successful responses; failed 4xx requests can be retried and evaluated again. Expired idempotency records are not automatically scheduled for deletion.
- DR-07 cleanup is manual and fail-closed. Off-host cleanup is not implemented; the cleanup command does not delete data while any required copy or prerequisite is unresolved. Keep cleanup timer disabled.
- Consent withdrawal has no supported workflow. The shipped privacy notice is a placeholder and requires owner/legal review before applicable real deployment.
- Source-address throttling budgets are per observed address, so users behind a shared venue NAT share that budget. Configure trusted proxy CIDRs explicitly.
- Time parsing retains a fixed-offset fallback rather than a full time-zone database.
- Roster and role list screens have bounded result sizes; some large-list workflows may need future paging.
- A roster override that deactivates a leader preserves their accountable assignment and its history. An authorized task manager must resolve or reassign unfinished responsibility. Volunteer membership removal cancels unfinished delegations in that membership.
- The owner has not decided whether successful recovery automatically clears a message's `UNCLASSIFIED` flag. Current processing preserves the flag; it is not silently cleared on a later successful classification.

## Deployment evidence still required

- Rehearse the USB/ADB reverse path on the actual designated phone. The backend sees a loopback socket peer and cannot independently prove how the host forwarded it.
- Verify Firebase Google Sign-In and FCM in the selected deployed project, including retries, foreground behavior and notification navigation. Verify optional Discord OAuth and slash-command configuration only if enabled.
- Validate Linux systemd/Caddy configuration and Windows service-account ACLs on the target hosts. Run the production hostname, HTTPS certificate and `/readyz` checks there.
- Complete the owner-controlled release signing, physical-device release rehearsal, disposable backup/restore drill, and deployment freeze checklist in [RELEASE.md](RELEASE.md).
- Complete performance/load evidence and the masked, consented evaluation evidence required by the SRS before any AI activation. The current AI subsystem is dormant.
