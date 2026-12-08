-- Путь папки поставщика, из которой пришла группа товаров (нормализованный
-- ключ очереди catalog-importer, `category_mappings.source_path_norm`).
--
-- Зачем: сопоставление папки присваивает категорию сразу всем её товарам
-- (UPDATE по этому пути), а возврат папки в очередь — снимает. Раньше товар
-- несопоставленной папки не записывался вовсе. category_id уже допускает NULL:
-- NULL = «ждёт категории», товар не публичен.
ALTER TABLE mydb.productgroup ADD COLUMN IF NOT EXISTS source_category_norm TEXT;

CREATE INDEX IF NOT EXISTS productgroup_company_source_category_idx
    ON mydb.productgroup (company_id, source_category_norm)
    WHERE source_category_norm IS NOT NULL;
