ALTER TABLE catalog_import.image_tasks
    ADD COLUMN IF NOT EXISTS worker_id TEXT NULL;

ALTER TABLE catalog_import.image_tasks
    ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ NULL;

CREATE INDEX IF NOT EXISTS idx_catalog_import_image_tasks_lease_recovery
    ON catalog_import.image_tasks (lease_expires_at)
    WHERE status = 'running';
