BEGIN;

ALTER TABLE customer.oauth_accounts
    ADD COLUMN IF NOT EXISTS delivery_address TEXT,
    ADD COLUMN IF NOT EXISTS delivery_geo     geography(Point, 4326);

COMMIT;
