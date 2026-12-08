-- Индекс по created_at у customer.sessions — для сводки мобильных аккаунтов в
-- админке (GET /admin/analytics/accounts, routers/admin_analytics_accounts.py).
--
-- «Заходили за период» считается по строкам сессий: строка появляется на
-- каждом входе и обновлении токена, то есть это косвенный признак, что
-- приложением пользовались. Таблица не чистится, и без индекса счёт за
-- неделю шёл бы полным сканом при каждом открытии экрана.
--
-- Права api_server приходят из ALTER DEFAULT PRIVILEGES миграции 157,
-- отдельный GRANT не нужен.

CREATE INDEX IF NOT EXISTS idx_customer_sessions_created_at
    ON customer.sessions (created_at);
