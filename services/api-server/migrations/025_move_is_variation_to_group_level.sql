-- Переносим is_variation с уровня вариантов (product_attributes) на уровень группы товаров.
-- is_variation — это свойство группы («ширина — ось вариации для этой группы»),
-- а не каждого варианта отдельно, поэтому хранить его в product_attributes — денормализация.

BEGIN;

-- Новая таблица: какие атрибуты являются осями вариации для каждой группы
CREATE TABLE IF NOT EXISTS mydb.productgroup_variation_attributes (
    productgroup_id integer NOT NULL,
    attribute_id    integer NOT NULL,
    PRIMARY KEY (productgroup_id, attribute_id),
    CONSTRAINT fk_pgva_productgroup FOREIGN KEY (productgroup_id)
        REFERENCES mydb.productgroup(id) ON DELETE CASCADE,
    CONSTRAINT fk_pgva_attribute FOREIGN KEY (attribute_id)
        REFERENCES mydb.attributes(id) ON DELETE CASCADE
);

-- Переносим существующие данные: для каждого варианта с is_variation=true
-- определяем группу и атрибут, вставляем в новую таблицу (ON CONFLICT игнорирует дубли)
INSERT INTO mydb.productgroup_variation_attributes (productgroup_id, attribute_id)
SELECT DISTINCT
    p.product_id       AS productgroup_id,
    a.id               AS attribute_id
FROM mydb.product_attributes pa
JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
JOIN mydb.attributes a        ON a.id  = av.attribute_id
JOIN mydb.products p          ON p.id  = pa.variant_id
WHERE pa.is_variation = true
ON CONFLICT DO NOTHING;

-- Удаляем is_variation из product_attributes
ALTER TABLE mydb.product_attributes DROP COLUMN IF EXISTS is_variation;

COMMIT;
