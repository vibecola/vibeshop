BEGIN;

ALTER TABLE customer.photo_generation_jobs
    DROP CONSTRAINT IF EXISTS photo_generation_jobs_idempotency_key_key;

ALTER TABLE customer.transactions
    DROP CONSTRAINT IF EXISTS transactions_idempotency_key_key;

CREATE UNIQUE INDEX IF NOT EXISTS ux_photo_generation_jobs_account_idempotency
    ON customer.photo_generation_jobs(account_id, idempotency_key);

CREATE UNIQUE INDEX IF NOT EXISTS ux_transactions_account_idempotency
    ON customer.transactions(account_id, idempotency_key);

COMMIT;
