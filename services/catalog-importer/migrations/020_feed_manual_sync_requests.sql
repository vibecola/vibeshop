-- Ручная синхронизация не должна скачивать фид внутри HTTP-запроса.
-- Сохраняем намерение в БД, чтобы планировщик подхватил его после ответа API
-- и чтобы запрос не потерялся при перезапуске процесса.
ALTER TABLE catalog_import.feed_sources
    ADD COLUMN IF NOT EXISTS sync_requested_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_feed_sources_sync_requested
    ON catalog_import.feed_sources (sync_requested_at)
    WHERE sync_requested_at IS NOT NULL;
