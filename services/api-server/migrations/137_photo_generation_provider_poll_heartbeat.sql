BEGIN;

ALTER TABLE customer.photo_generation_jobs
    ADD COLUMN IF NOT EXISTS provider_polled_at TIMESTAMPTZ;

COMMIT;
