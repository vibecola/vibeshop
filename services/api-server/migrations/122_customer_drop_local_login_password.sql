-- 122_customer_drop_local_login_password.sql
-- Убираем вход по логину/паролю для local-аккаунтов: passwordless-вход по email
-- (magic link) полностью заменил его. Колонки login и password_hash, добавленные
-- в 117_customer_local_auth.sql, и уникальный индекс по логину больше не нужны.
-- Колонка email СОХРАНЯЕТСЯ — по ней резолвится/создаётся аккаунт при входе.
--
-- ВНИМАНИЕ: применяется вручную (авто-раннера миграций нет). Существующие
-- local-аккаунты, у которых был только логин без email, после этого войти не
-- смогут (см. раздел «Out of scope» в плане).

DROP INDEX IF EXISTS customer.uq_oauth_accounts_login;

ALTER TABLE customer.oauth_accounts
    DROP COLUMN IF EXISTS login,
    DROP COLUMN IF EXISTS password_hash;
