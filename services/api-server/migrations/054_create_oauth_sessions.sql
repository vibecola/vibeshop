-- Customer refresh sessions. Multiple devices per OAuth account are supported.

BEGIN;

CREATE TABLE customer.sessions (
    id                  BIGSERIAL       PRIMARY KEY,
    oauth_account_id    BIGINT          NOT NULL REFERENCES customer.oauth_accounts(id) ON DELETE CASCADE,
    refresh_token_hash  TEXT            NOT NULL UNIQUE,
    device_id           varchar(255)    NOT NULL,
    platform            varchar(16)     NOT NULL,
    ip_address          INET,
    user_agent          TEXT,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    expires_at          TIMESTAMPTZ     NOT NULL,
    last_used_at        TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    is_revoked          BOOLEAN         NOT NULL DEFAULT FALSE
);

CREATE INDEX idx_customer_sessions_oauth_account_id
    ON customer.sessions(oauth_account_id)
    WHERE is_revoked = FALSE;

CREATE INDEX idx_customer_sessions_expires_at
    ON customer.sessions(expires_at)
    WHERE is_revoked = FALSE;

COMMIT;
