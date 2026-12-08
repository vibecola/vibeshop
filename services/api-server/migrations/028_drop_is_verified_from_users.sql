-- users.is_verified не используется в коде приложения (легаси поле).
-- Верификация пользователей происходит на уровне companies.is_verified и specialists.is_verified.
ALTER TABLE mydb.users DROP COLUMN is_verified;
