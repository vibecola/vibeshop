-- ============================================================
-- Migration: Make importer_slug nullable, set generic slugs to NULL
-- Date: 2026-03-26
-- ============================================================
-- NULL теперь означает «стандартный импортёр» (csv_generic / xlsx).
-- Специфичное значение остаётся только у компаний с проприетарным парсером.
-- ============================================================

-- Убираем NOT NULL и DEFAULT
ALTER TABLE mydb.companies
    ALTER COLUMN importer_slug DROP NOT NULL,
    ALTER COLUMN importer_slug DROP DEFAULT;

-- Сбрасываем csv_generic и xlsx → NULL
UPDATE mydb.companies
SET importer_slug = NULL
WHERE importer_slug IN ('csv_generic', 'xlsx');

COMMENT ON COLUMN mydb.companies.importer_slug IS
    'Slug парсера для импорта товаров. NULL или отсутствие значения означает стандартный формат. '
    'Специфичное значение (напр. «mtmltd») — проприетарный формат поставщика, требующий отдельного парсера.';