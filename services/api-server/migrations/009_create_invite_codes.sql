-- migrations/009_create_invite_codes.sql

CREATE TABLE mydb.invite_codes (
    id           SERIAL PRIMARY KEY,
    token        VARCHAR(128) UNIQUE NOT NULL,
    role         VARCHAR(20) NOT NULL CHECK (role IN ('designer', 'expert')),
    company_name VARCHAR(255),
    is_used      BOOLEAN NOT NULL DEFAULT false,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    used_at      TIMESTAMPTZ
);

CREATE INDEX idx_invite_codes_token ON mydb.invite_codes (token);