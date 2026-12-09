-- ============================================================
-- Migration: аудит импортов
--   * jobs.request_ip — IP инициатора импорта (кто запустил)
--   * import_deletions — журнал удалённых товаров (delete_missing):
--     какие именно product_id / SKU были удалены в рамках apply-job.
-- Назначение: разрешать спор «вы удалили наши товары» — хранить
-- исходный файл (см. cleanup.py), кто запустил и что именно удалено.
-- ============================================================

ALTER TABLE catalog_import.jobs
    ADD COLUMN IF NOT EXISTS request_ip TEXT;

CREATE TABLE IF NOT EXISTS catalog_import.import_deletions (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id      UUID NOT NULL REFERENCES catalog_import.jobs(id) ON DELETE CASCADE,
    company_id  INT NOT NULL,
    product_id  INT,
    sku         TEXT,
    deleted_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_catalog_import_deletions_job
    ON catalog_import.import_deletions (job_id);

CREATE INDEX IF NOT EXISTS idx_catalog_import_deletions_company
    ON catalog_import.import_deletions (company_id, deleted_at DESC);
