CREATE TABLE mydb.password_reset_tokens (
    id          SERIAL PRIMARY KEY,
    token       UUID        NOT NULL DEFAULT gen_random_uuid(),
    user_id     INTEGER     NOT NULL REFERENCES mydb.users(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at  TIMESTAMPTZ NOT NULL DEFAULT NOW() + INTERVAL '24 hours',
    used_at     TIMESTAMPTZ,
    is_used     BOOLEAN     NOT NULL DEFAULT FALSE
);

CREATE UNIQUE INDEX ON mydb.password_reset_tokens(token);
CREATE        INDEX ON mydb.password_reset_tokens(user_id);
