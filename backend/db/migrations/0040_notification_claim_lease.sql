-- 0040_notification_claim_lease.sql: record when a delivery worker claimed a
-- SENDING row so a live claim is never reset by another worker. Existing
-- SENDING rows keep NULL and are treated as stale legacy claims at the next
-- recovery pass. claimed_at is cleared when an attempt finishes or is recovered.
ALTER TABLE notification ADD COLUMN claimed_at TEXT
    CHECK (claimed_at IS NULL OR length(trim(claimed_at)) > 0);

CREATE INDEX ix_notification_delivery_state
    ON notification (delivery_state, claimed_at);
