-- Обновляем модель статусов: вместо старых validating/validated/pending
-- используем единый набор queued/running/done/failed.
ALTER TABLE catalog_import.jobs DROP CONSTRAINT catalog_import_jobs_status_check;

UPDATE catalog_import.jobs
   SET status = 'queued'
 WHERE status IN ('validating', 'validated', 'pending');

UPDATE catalog_import.jobs
   SET status = 'failed'
 WHERE status NOT IN ('queued', 'running', 'done', 'failed');

ALTER TABLE catalog_import.jobs
    ADD CONSTRAINT catalog_import_jobs_status_check
    CHECK (status IN ('queued', 'running', 'done', 'failed'));

-- Делаем фазу обязательной и ограничиваем её validate/apply.
UPDATE catalog_import.jobs SET phase = 'apply' WHERE phase IS NULL;

ALTER TABLE catalog_import.jobs ALTER COLUMN phase SET NOT NULL;

ALTER TABLE catalog_import.jobs
    ADD CONSTRAINT catalog_import_jobs_phase_check
    CHECK (phase IN ('validate', 'apply'));

-- Связываем apply-job с исходной validate-job.
ALTER TABLE catalog_import.jobs
    ADD COLUMN parent_job_id UUID REFERENCES catalog_import.jobs(id);

-- Пересоздаём индексы под новую модель очереди и восстановления.
DROP INDEX IF EXISTS catalog_import.idx_catalog_import_jobs_queued_at;

CREATE INDEX idx_catalog_import_jobs_queue_position
    ON catalog_import.jobs (phase, created_at)
    WHERE status IN ('queued', 'running');

DROP INDEX IF EXISTS catalog_import.idx_catalog_import_jobs_recovery;

CREATE INDEX idx_catalog_import_jobs_recovery
    ON catalog_import.jobs (status, lease_expires_at)
    WHERE status = 'running';

CREATE INDEX idx_catalog_import_jobs_parent
    ON catalog_import.jobs (parent_job_id)
    WHERE parent_job_id IS NOT NULL;
