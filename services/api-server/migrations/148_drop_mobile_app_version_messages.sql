-- Удалить тексты предупреждения и блокировки, если миграция 147 уже применялась
-- в варианте, где эти колонки ещё существовали.

BEGIN;

ALTER TABLE mydb.mobile_app_versions
    DROP COLUMN IF EXISTS warn_message,
    DROP COLUMN IF EXISTS block_message;

COMMIT;
