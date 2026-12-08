BEGIN;

-- Soft-delete товаров: пропавшие из импорта/фида товары помечаются deleted_at,
-- а не удаляются физически. Скрываются из выдачи/Typesense, воскрешаются upsert-ом.
ALTER TABLE mydb.products
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;

-- Частичный индекс по «живым» товарам компании — выдача всегда фильтрует
-- deleted_at IS NULL, индекс держит этот предикат дешёвым (products.company_id
-- денормализован из productgroup в миграции 033).
CREATE INDEX IF NOT EXISTS idx_products_not_deleted
    ON mydb.products (company_id)
    WHERE deleted_at IS NULL;

COMMIT;
