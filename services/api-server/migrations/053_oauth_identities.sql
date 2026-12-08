-- Customer OAuth accounts. One row per provider account (VK now, Yandex later).

BEGIN;

CREATE SCHEMA IF NOT EXISTS customer;

CREATE TABLE customer.oauth_accounts (
    id                BIGSERIAL       PRIMARY KEY,
    provider          varchar(32)     NOT NULL,
    provider_user_id  varchar(64)     NOT NULL,
    platform          varchar(16)     NOT NULL,
    access_token      text,
    refresh_token     text,
    id_token          text,
    token_expires_at  timestamptz,
    created_at        timestamptz     NOT NULL DEFAULT NOW(),
    updated_at        timestamptz     NOT NULL DEFAULT NOW(),
    UNIQUE (provider, provider_user_id, platform)
);

COMMIT;
