-- Расширяем enum статусов: добавляем awaiting_apply, downloading_images, done_with_warnings.
ALTER TABLE catalog_import.jobs DROP CONSTRAINT catalog_import_jobs_status_check;

ALTER TABLE catalog_import.jobs
    ADD CONSTRAINT catalog_import_jobs_status_check
    CHECK (status IN (
        'queued',
        'running',
        'awaiting_apply',
        'downloading_images',
        'done',
        'done_with_warnings',
        'failed'
    ));

-- Добавляем шаг внутри running (parsing/validating/applying/finalizing).
ALTER TABLE catalog_import.jobs ADD COLUMN IF NOT EXISTS step TEXT NULL;

ALTER TABLE catalog_import.jobs
    ADD CONSTRAINT catalog_import_jobs_step_check
    CHECK (step IS NULL OR step IN ('parsing', 'validating', 'applying', 'finalizing'));

-- Reclaim-индекс под новую модель (по lease_expires_at, только running).
DROP INDEX IF EXISTS catalog_import.idx_catalog_import_jobs_recovery;

CREATE INDEX idx_catalog_import_jobs_recovery
    ON catalog_import.jobs (lease_expires_at)
    WHERE status = 'running';

-- Идемпотентность image_tasks: повторный прогон не дублирует.
CREATE UNIQUE INDEX IF NOT EXISTS uq_catalog_import_image_tasks_job_product_url
    ON catalog_import.image_tasks (job_id, product_id, source_url);
