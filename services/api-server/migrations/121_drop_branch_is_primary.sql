-- 121: убираем концепцию «главного» филиала
--
-- Флаг is_primary был нужен лишь чтобы детерминированно выбрать один адрес
-- для карточки товара и порядок в списке. Теперь адрес выбирается по возрасту
-- филиала (самый старый = первый по id), отдельный флаг не нужен.

DROP INDEX IF EXISTS mydb.uq_company_branches_primary;
ALTER TABLE mydb.company_branches DROP COLUMN IF EXISTS is_primary;
