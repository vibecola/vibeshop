-- ============================================================
-- Migration: источники фидов для автосинка каталога по URL (YML и др.)
--   * feed_sources — URL фида + интервал + состояние синхронизации.
--   * jobs.feed_source_id — связь задачи с источником (NULL = ручная загрузка).
--   * jobs.auto_apply — validate-задача сама ставит apply по завершении.
-- ============================================================

CREATE TABLE IF NOT EXISTS catalog_import.feed_sources (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id          INT NOT NULL,
    url                 TEXT NOT NULL,
    importer_slug       TEXT NOT NULL DEFAULT 'yml',
    interval_hours      INT NOT NULL CHECK (interval_hours >= 1),
    enabled             BOOLEAN NOT NULL DEFAULT true,
    delete_missing      BOOLEAN NOT NULL DEFAULT true,
    last_sync_at        TIMESTAMPTZ,
    next_sync_at        TIMESTAMPTZ,
    last_feed_hash      TEXT,            -- sha256 тела: пропуск неизменённого фида
    last_sync_status    TEXT,            -- ok | failed | skipped_unchanged | running
    last_sync_error     TEXT,
    last_job_id         UUID,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (company_id, url)
);

CREATE INDEX IF NOT EXISTS idx_feed_sources_due
    ON catalog_import.feed_sources (next_sync_at)
    WHERE enabled;

CREATE INDEX IF NOT EXISTS idx_feed_sources_company
    ON catalog_import.feed_sources (company_id);

ALTER TABLE catalog_import.jobs
    ADD COLUMN IF NOT EXISTS feed_source_id UUID;  -- NULL = ручная загрузка

ALTER TABLE catalog_import.jobs
    ADD COLUMN IF NOT EXISTS auto_apply BOOLEAN NOT NULL DEFAULT false;
