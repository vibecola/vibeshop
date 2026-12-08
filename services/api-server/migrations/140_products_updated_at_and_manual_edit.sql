-- ============================================================
-- mydb.products: отслеживание правок
--
--   updated_at       — любое изменение строки (в т.ч. массовый импорт),
--                      проставляется триггером;
--   manual_edited_at — правка из кабинета компании её владельцем.
--                      Импорт и админ (правка «за компанию») её НЕ трогают.
--
-- Нужно, чтобы отличать «компания сама ведёт каталог» от
-- «каталог наполнили мы импортом, аккаунт пассивный».
-- Косвенный признак для создания уже есть: external_id IS NULL.
-- ============================================================

ALTER TABLE mydb.products ADD COLUMN IF NOT EXISTS updated_at timestamptz;
ALTER TABLE mydb.products ADD COLUMN IF NOT EXISTS manual_edited_at timestamptz;

-- Бэкофилл: created_at хранится без таймзоны и писался CURRENT_TIMESTAMP,
-- то есть в локальной зоне сервера — так её и интерпретируем.
UPDATE mydb.products
   SET updated_at = created_at AT TIME ZONE current_setting('TimeZone')
 WHERE updated_at IS NULL;

ALTER TABLE mydb.products ALTER COLUMN updated_at SET DEFAULT now();

-- Функция определена в миграции 006, здесь подстраховываемся
-- на случай применения миграций не по порядку.
CREATE OR REPLACE FUNCTION mydb.set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_products_updated_at ON mydb.products;

CREATE TRIGGER trg_products_updated_at
    BEFORE UPDATE ON mydb.products
    FOR EACH ROW EXECUTE FUNCTION mydb.set_updated_at();

-- Отчёт по активности спрашивает только «а есть ли вообще ручные правки»,
-- поэтому частичный индекс — он на порядки меньше полного.
CREATE INDEX IF NOT EXISTS idx_products_manual_edited_at
    ON mydb.products (manual_edited_at DESC)
    WHERE manual_edited_at IS NOT NULL;
