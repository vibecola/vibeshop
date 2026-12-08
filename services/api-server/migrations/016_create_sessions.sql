CREATE TABLE mydb.sessions (
    id                  BIGSERIAL       PRIMARY KEY,
    user_id             INTEGER         NOT NULL REFERENCES mydb.users(id) ON DELETE CASCADE,
    refresh_token_hash  TEXT            NOT NULL UNIQUE,
    ip_address          INET,
    user_agent          TEXT,
    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    expires_at          TIMESTAMPTZ     NOT NULL,
    last_used_at        TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    is_revoked          BOOLEAN         NOT NULL DEFAULT FALSE
);

CREATE INDEX idx_sessions_user_id ON mydb.sessions(user_id);
CREATE INDEX idx_sessions_expires_at ON mydb.sessions(expires_at) WHERE is_revoked = FALSE;
