-- NEC-292: durability fields for Redis Streams based imports

ALTER TABLE mydb.import_jobs
    ADD COLUMN IF NOT EXISTS worker_id        TEXT,
    ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS attempt          SMALLINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS command          TEXT,
    ADD COLUMN IF NOT EXISTS queued_at        TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS no_delete        BOOLEAN NOT NULL DEFAULT false;

ALTER TABLE mydb.import_jobs
    DROP CONSTRAINT IF EXISTS import_jobs_command_check;

ALTER TABLE mydb.import_jobs
    ADD CONSTRAINT import_jobs_command_check
    CHECK (command IS NULL OR command IN ('validate', 'apply'));

CREATE INDEX IF NOT EXISTS idx_import_jobs_recovery
    ON mydb.import_jobs (status, lease_expires_at)
    WHERE status IN ('validating', 'pending', 'running');

CREATE INDEX IF NOT EXISTS idx_import_jobs_queued_at
    ON mydb.import_jobs (queued_at)
    WHERE status IN ('validating', 'pending');
