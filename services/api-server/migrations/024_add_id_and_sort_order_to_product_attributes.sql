-- Добавляем id и sort_order в product_attributes для поддержки переупорядочивания

BEGIN;

-- Добавляем serial id
ALTER TABLE mydb.product_attributes ADD COLUMN id SERIAL;

-- Добавляем sort_order
ALTER TABLE mydb.product_attributes ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0;

-- Проставляем sort_order для существующих записей (по порядку создания)
WITH numbered AS (
    SELECT variant_id, attribute_value_id,
           ROW_NUMBER() OVER (PARTITION BY variant_id ORDER BY created_at, attribute_value_id) - 1 AS rn
    FROM mydb.product_attributes
)
UPDATE mydb.product_attributes pa
SET sort_order = n.rn
FROM numbered n
WHERE pa.variant_id = n.variant_id AND pa.attribute_value_id = n.attribute_value_id;

COMMIT;
