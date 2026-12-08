-- Миграция: удаление поля is_primary из product_images
-- Главное изображение теперь определяется по sort_order (первое = обложка)

BEGIN;

-- Фиксируем расхождения: у 2 товаров is_primary указывает не на первое по sort_order.
-- Ставим sort_order = -1 для is_primary картинок, которые не первые по sort_order,
-- чтобы после удаления колонки обложка не сменилась.
UPDATE mydb.product_images pi
SET sort_order = -1
FROM (
    -- is_primary картинки, которые НЕ совпадают с первой по sort_order
    WITH first_by_sort AS (
        SELECT DISTINCT ON (variant_id) id, variant_id
        FROM mydb.product_images
        ORDER BY variant_id, sort_order ASC NULLS LAST, id ASC
    )
    SELECT p.id
    FROM mydb.product_images p
    LEFT JOIN first_by_sort f ON p.id = f.id
    WHERE p.is_primary = true AND f.id IS NULL
) mismatched
WHERE pi.id = mismatched.id;

-- Удаляем индекс
DROP INDEX IF EXISTS mydb.idx_product_images_primary;

-- Удаляем колонку
ALTER TABLE mydb.product_images DROP COLUMN IF EXISTS is_primary;

COMMIT;
