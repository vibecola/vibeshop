-- Подписки браузеров на уведомления о новых заказах (NEC-456).
--
-- Строка — пара «браузер × логин». Аккаунт компании — один логин, которым
-- пользуются несколько человек с разных устройств, и каждое устройство
-- подписывается само: общий флаг на mydb.companies выключал бы уведомления
-- всем сразу. Флага «включено» нет вовсе — его роль играет сама строка.
--
-- Ключ (endpoint, user_id), а не endpoint: в одном браузере бывают два
-- аккаунта, и подписка второго не должна затирать подписку первого.
--
-- Ни company_id, ни family_id. Владелец — логин: компания находит его через
-- companies.user_id. Ко входу подписка не привязана сознательно: компании
-- выходят и входят по нескольку раз в день, и уведомления не должны от этого
-- пропадать. Ненужное устройство отключают из списка в /account.
--
-- Права api_server приходят из ALTER DEFAULT PRIVILEGES миграции 157 (таблицы
-- и последовательности mydb), отдельный GRANT не нужен.
CREATE TABLE IF NOT EXISTS mydb.push_subscriptions (
    id               bigserial   PRIMARY KEY,
    user_id          integer     NOT NULL REFERENCES mydb.users(id) ON DELETE CASCADE,
    endpoint         text        NOT NULL,
    p256dh           text        NOT NULL,
    auth             text        NOT NULL,
    user_agent       text        NOT NULL DEFAULT '',
    -- Client Hints (только Chromium): модель телефона и версия системы, которых
    -- в урезанном User-Agent нет.
    device_model     text,
    platform_version text,
    -- iPad в Safari представляется Mac; отличает его только сенсорный экран.
    is_touch         boolean     NOT NULL DEFAULT false,
    created_at       timestamptz NOT NULL DEFAULT now(),
    last_success_at  timestamptz,
    CONSTRAINT push_subscriptions_endpoint_user_key UNIQUE (endpoint, user_id)
);

CREATE INDEX IF NOT EXISTS push_subscriptions_user_id_idx
    ON mydb.push_subscriptions (user_id);
