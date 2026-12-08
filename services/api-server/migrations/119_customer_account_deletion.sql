-- 119_customer_account_deletion.sql
-- Удаление аккаунта мобильного пользователя (customer.oauth_accounts).
--
-- Требование сторов (Apple 5.1.1(v) / Google Play) и закона (152-ФЗ / GDPR):
-- пользователь может удалить аккаунт из приложения. Реального DELETE строки не
-- делаем — на customer.oauth_accounts висят FK ON DELETE RESTRICT из
-- orders.orders и payments.payments (заказы/платежи обязаны храниться для
-- бухгалтерии). Поэтому используется тот же паттерн, что и для mydb.users:
--
--   1. deleted_at     — мягкое удаление. Аккаунт сразу отключается (сессии
--                        отзываются, токены провайдера чистятся). 30-дневный
--                        грейс: повторный вход тем же пользователем воскрешает
--                        аккаунт (deleted_at сбрасывается).
--   2. anonymized_at  — по истечении грейса фоновый джоб обезличивает перс.
--                        данные (ФИО, телефон, email, логин, адрес, токены),
--                        а provider_user_id заменяет на тумбстоун
--                        'deleted:'||id, освобождая натуральный ключ и
--                        частичные unique-индексы по login/email. Строка
--                        остаётся ради обезличенных заказов/платежей.

ALTER TABLE customer.oauth_accounts
    ADD COLUMN IF NOT EXISTS deleted_at    timestamptz,
    ADD COLUMN IF NOT EXISTS anonymized_at timestamptz;

-- Быстрый отбор аккаунтов с истёкшим грейсом для фонового джоба анонимизации.
CREATE INDEX IF NOT EXISTS idx_oauth_accounts_pending_anonymize
    ON customer.oauth_accounts (deleted_at)
    WHERE deleted_at IS NOT NULL AND anonymized_at IS NULL;
