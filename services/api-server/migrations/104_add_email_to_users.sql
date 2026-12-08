-- 104_add_email_to_users.sql
-- Добавляет email пользователю.
--
-- Email опционален: у уже существующих пользователей его нет (регистрация
-- исторически шла по логину/паролю). Уникальность — без учёта регистра и
-- только среди не удалённых аккаунтов (частичный уникальный индекс), чтобы
-- освобождённый при soft-delete адрес можно было занять заново.

ALTER TABLE mydb.users ADD COLUMN email varchar(255);

CREATE UNIQUE INDEX users_email_unique
    ON mydb.users (lower(email))
    WHERE email IS NOT NULL AND deleted_at IS NULL;
