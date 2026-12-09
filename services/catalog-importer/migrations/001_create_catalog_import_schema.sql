-- ============================================================
-- Migration: Create catalog_import schema and tables
-- Date: 2026-04-22
-- ============================================================

CREATE TABLE IF NOT EXISTS catalog_import.company_settings (
    company_id              INT PRIMARY KEY,
    custom_importer_slug    TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS catalog_import.jobs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id          INT NOT NULL,
    file_path           TEXT NOT NULL,
    source_filename     TEXT,
    importer_slug       TEXT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'pending',
    phase               TEXT,
    progress            SMALLINT NOT NULL DEFAULT 0,
    stats               JSONB,
    error_text          TEXT,
    worker_id           TEXT,
    lease_expires_at    TIMESTAMPTZ,
    attempt             SMALLINT NOT NULL DEFAULT 0,
    queued_at           TIMESTAMPTZ,
    no_delete           BOOLEAN NOT NULL DEFAULT false,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at          TIMESTAMPTZ,
    finished_at         TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT catalog_import_jobs_progress_check
        CHECK (progress >= 0 AND progress <= 100),
    CONSTRAINT catalog_import_jobs_status_check
        CHECK (status IN ('validating', 'validated', 'pending', 'running', 'done', 'failed'))
);

CREATE TABLE IF NOT EXISTS catalog_import.image_tasks (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id                  UUID NOT NULL REFERENCES catalog_import.jobs(id) ON DELETE CASCADE,
    company_id              INT NOT NULL,
    product_id              INT,
    source_url              TEXT NOT NULL,
    sort_order              INT NOT NULL DEFAULT 0,
    publish_after_upload    BOOLEAN NOT NULL DEFAULT false,
    status                  TEXT NOT NULL DEFAULT 'pending',
    attempt                 SMALLINT NOT NULL DEFAULT 0,
    error_text              TEXT,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at              TIMESTAMPTZ,
    finished_at             TIMESTAMPTZ,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT catalog_import_image_tasks_status_check
        CHECK (status IN ('pending', 'running', 'done', 'failed'))
);

CREATE INDEX IF NOT EXISTS idx_catalog_import_jobs_company_created
    ON catalog_import.jobs (company_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_catalog_import_jobs_recovery
    ON catalog_import.jobs (status, lease_expires_at)
    WHERE status IN ('validating', 'pending', 'running');

CREATE INDEX IF NOT EXISTS idx_catalog_import_jobs_queued_at
    ON catalog_import.jobs (queued_at)
    WHERE status IN ('validating', 'pending');

CREATE INDEX IF NOT EXISTS idx_catalog_import_image_tasks_job
    ON catalog_import.image_tasks (job_id);

CREATE INDEX IF NOT EXISTS idx_catalog_import_image_tasks_pickup
    ON catalog_import.image_tasks (status, attempt, created_at)
    WHERE status IN ('pending', 'failed');

CREATE INDEX IF NOT EXISTS idx_catalog_import_image_tasks_company
    ON catalog_import.image_tasks (company_id, created_at DESC);
