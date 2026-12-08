-- 117_customer_local_auth.sql
-- Локальная (логин/пароль) регистрация и вход для пользователей мобильного
-- приложения.
--
-- До этого мобильные пользователи (customer.oauth_accounts) появлялись только
-- через OAuth-провайдеров (VK / Yandex). Теперь добавляется провайдер `local`:
-- аккаунт создаётся по логину и паролю, email — необязательный.
--
-- Схема хранения:
--   provider          = 'local'
--   provider_user_id  = логин (для совместимости с составным ключом
--                        (provider, provider_user_id, platform))
--   platform          = 'local' (один аккаунт на логин вне зависимости от
--                        устройства; платформа сессии живёт в customer.sessions)
--   login             = логин, показываемый пользователю
--   password_hash     = Argon2-хеш пароля
--   email             = необязательный email
--
-- Уникальность логина и email — без учёта регистра, только среди аккаунтов, где
-- они заданы (у OAuth-строк эти поля NULL и в индекс не попадают).

ALTER TABLE customer.oauth_accounts
    ADD COLUMN IF NOT EXISTS login         varchar(50),
    ADD COLUMN IF NOT EXISTS password_hash text,
    ADD COLUMN IF NOT EXISTS email         varchar(255);

CREATE UNIQUE INDEX IF NOT EXISTS uq_oauth_accounts_login
    ON customer.oauth_accounts (lower(login))
    WHERE login IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_oauth_accounts_email
    ON customer.oauth_accounts (lower(email))
    WHERE email IS NOT NULL;
