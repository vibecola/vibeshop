BEGIN;

ALTER TABLE customer.oauth_accounts
    ADD COLUMN IF NOT EXISTS full_name TEXT,
    ADD COLUMN IF NOT EXISTS phone     TEXT;

COMMIT;
