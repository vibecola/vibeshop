-- 141: приоритет выдачи категорий внутри комнаты (NEC-486)
-- Порядок категорий в комнате задаётся вручную: ORDER BY rc.sort_order, c.name.
-- Дефолт 0 у всех существующих связей => порядок по имени, как было до миграции.

ALTER TABLE mydb.room_categories
    ADD COLUMN IF NOT EXISTS sort_order integer NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_room_categories_room_sort
    ON mydb.room_categories (room_id, sort_order);
