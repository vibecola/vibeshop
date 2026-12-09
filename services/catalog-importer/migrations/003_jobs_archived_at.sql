ALTER TABLE catalog_import.jobs
    ADD COLUMN archived_at TIMESTAMPTZ;

CREATE INDEX idx_catalog_import_jobs_archived_at
    ON catalog_import.jobs (archived_at)
    WHERE archived_at IS NOT NULL;

CREATE INDEX idx_catalog_import_jobs_failed_unarchived
    ON catalog_import.jobs (created_at)
    WHERE status = 'failed' AND archived_at IS NULL;
