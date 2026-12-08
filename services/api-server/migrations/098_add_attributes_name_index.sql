-- 098: Индекс на attributes.name для bulk-резолва атрибутов при импорте
--
-- ProductImportService.apply_batch / resolve_attributes_bulk ищет атрибуты по
-- name (WHERE name = ANY(...)). Без индекса это seq scan на каждый батч импорта.

BEGIN;

CREATE INDEX IF NOT EXISTS idx_attributes_name
    ON mydb.attributes (name);

COMMIT;
