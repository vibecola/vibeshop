-- Исходное описание и первоначальный список после проверки: для разбора ошибок
-- классификации. Старые проекты остаются без исходника; тексты не восстанавливаем.
BEGIN;
ALTER TABLE mydb.procurement_requests
    ADD COLUMN source_text text,
    ADD COLUMN initial_positions jsonb;
COMMIT;
