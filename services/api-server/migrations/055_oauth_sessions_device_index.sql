-- Composite index for revoke_for_device: filters by account + device in one scan.

BEGIN;

CREATE INDEX idx_customer_sessions_account_device
    ON customer.sessions(oauth_account_id, device_id)
    WHERE is_revoked = FALSE;

COMMIT;
