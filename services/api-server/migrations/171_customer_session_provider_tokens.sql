-- 171: Платформа и токены провайдера — у сессии, а не у аккаунта (NEC-415).
--
-- Аккаунт искался по (provider, provider_user_id, platform), поэтому человек,
-- вошедший через VK с айфона и с андроида, получал два аккаунта: два баланса,
-- две истории заказов, два QR. Платформа — свойство устройства, и в
-- customer.sessions она лежит с миграции 054. Теперь аккаунт — это
-- (provider, provider_user_id), а сессий с разных платформ у него сколько угодно.
--
-- Токены VK/Яндекса уезжают туда же. У VK ID приложения для iOS и Android
-- разные, токен выдан приложением конкретной платформы и обновляется только им
-- (и с тем device_id, с которым выдан). В одной строке аккаунта поместилась бы
-- одна пара, и вход с андроида затёр бы айфону его токены.
--
-- Токены НЕ копируются. Существующие сессии получают tokens_on_account = TRUE
-- (значение по умолчанию заполняет все строки) и читают токены из аккаунта, как
-- раньше. Новый код создаёт сессию с FALSE и своими токенами, а старая сессия
-- переезжает на свои при первом обновлении пары. Копирование гонялось бы со
-- старым api-server, который работает, пока идёт миграция: он обновил бы токены
-- в аккаунте уже после копии, и VK отверг бы скопированный refresh-токен. По той
-- же причине DEFAULT TRUE: сессию, заведённую старым кодом в эти секунды, новый
-- код прочтёт правильно.
--
-- Колонка platform и старый ключ (provider, provider_user_id, platform) пока
-- остаются — на них держится старый код до переключения. Новый код их не читает
-- и platform не пишет. Удалить platform, токены аккаунта, старый ключ и
-- tokens_on_account — следующей миграцией, когда истекут сессии, заведённые до
-- этой (REFRESH_TOKEN_EXPIRE_DAYS, 30 дней):
--   SELECT count(*) FROM customer.sessions
--    WHERE tokens_on_account AND NOT is_revoked AND expires_at >= now();

ALTER TABLE customer.sessions
    ADD COLUMN IF NOT EXISTS access_token      text,
    ADD COLUMN IF NOT EXISTS refresh_token     text,
    ADD COLUMN IF NOT EXISTS id_token          text,
    ADD COLUMN IF NOT EXISTS token_expires_at  timestamptz,
    ADD COLUMN IF NOT EXISTS tokens_on_account boolean NOT NULL DEFAULT TRUE;

COMMENT ON COLUMN customer.sessions.tokens_on_account IS
    'Сессия заведена до миграции 171: токены провайдера лежат в customer.oauth_accounts, пока пара не обновится';

ALTER TABLE customer.oauth_accounts
    ALTER COLUMN platform DROP NOT NULL;

-- Два аккаунта одного человека склеивать молча нельзя: у каждого свой баланс,
-- заказы и сгенерированные фото. На проде 2026-09-15 таких нет; если найдутся —
-- миграция остановится, и сводить их придётся руками.
DO $$
DECLARE
    dup integer;
BEGIN
    SELECT count(*) INTO dup
      FROM (
          SELECT 1
            FROM customer.oauth_accounts
           GROUP BY provider, provider_user_id
          HAVING count(*) > 1
      ) d;
    IF dup > 0 THEN
        RAISE EXCEPTION
            'Миграция 171: у % человек несколько аккаунтов одного провайдера на разных платформах — свести вручную',
            dup;
    END IF;
END;
$$;

CREATE UNIQUE INDEX IF NOT EXISTS uq_oauth_accounts_provider_user
    ON customer.oauth_accounts (provider, provider_user_id);
