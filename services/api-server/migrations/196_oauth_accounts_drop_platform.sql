-- 196: У аккаунта больше нет платформы (NEC-415).
--
-- Платформа — свойство устройства: у одного человека сессии и с айфона, и с
-- андроида, и лежит она в customer.sessions с миграции 054. Миграция 171
-- перевела аккаунт на ключ (provider, provider_user_id) и оставила колонку
-- только ради старого api-server, который работал, пока она шла. С тех пор
-- колонку никто не читает и не пишет: у аккаунтов, заведённых после 171, в ней
-- NULL, а отчёт по платформам берёт её из последней сессии.
--
-- Старый ключ (provider, provider_user_id, platform) снимается здесь же — он
-- единственное, что держалось на колонке. Единственность человека обеспечивает
-- uq_oauth_accounts_provider_user из 171.
--
-- Токены аккаунта и customer.sessions.tokens_on_account остаются: сессии,
-- заведённые до 171, читают refresh-токен провайдера из аккаунта до первого
-- обновления пары. Их убирать отдельной миграцией, когда запрос вернёт 0:
--   SELECT count(*) FROM customer.sessions
--    WHERE tokens_on_account AND NOT is_revoked AND expires_at >= now();

ALTER TABLE customer.oauth_accounts
    DROP CONSTRAINT IF EXISTS oauth_accounts_provider_provider_user_id_platform_key;

ALTER TABLE customer.oauth_accounts
    DROP COLUMN IF EXISTS platform;
