-- Удаляем триггер, который поддерживал денормализованный кэш search_attributes.
-- Source of truth — таблица product_attributes; Typesense перейдёт на JOIN.
DROP TRIGGER IF EXISTS trg_product_attributes_update ON mydb.product_attributes;
DROP FUNCTION IF EXISTS mydb.update_product_variant_search_attributes();

-- Удаляем GIN-индекс и саму колонку
DROP INDEX IF EXISTS mydb.idx_product_variants_search_attributes;
ALTER TABLE mydb.products DROP COLUMN IF EXISTS search_attributes;
