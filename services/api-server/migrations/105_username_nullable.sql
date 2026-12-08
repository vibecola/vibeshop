-- 105_username_nullable.sql
-- Делает username необязательным.
--
-- При регистрации по email логином служит сам email, а отдельное имя
-- пользователя не запрашивается. Такие аккаунты создаются с username = NULL
-- (его можно задать позже через смену имени). Уникальный индекс по username
-- трогать не нужно: PostgreSQL считает NULL-ы различными, поэтому несколько
-- аккаунтов без username сосуществуют без конфликта.

ALTER TABLE mydb.users ALTER COLUMN username DROP NOT NULL;
