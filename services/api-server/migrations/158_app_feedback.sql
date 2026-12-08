-- 158_app_feedback.sql
-- Обращения «сообщить о проблеме» из мобильного приложения.
--
-- Отдельно от support.tickets и намеренно: тот тикет — тред (статусы,
-- назначение админа, счётчики непрочитанного, редактирование сообщений), и его
-- автор — mydb.users, тогда как автор здесь живёт в customer.oauth_accounts.
-- Это разные последовательности id, в user_id мобильный аккаунт не положить, а
-- nullable-автор развалил бы is_mine и непрочитанное во всей админке тикетов.
-- Здесь переписки нет вовсе: приняли текст с фотографиями, ответили почтой.
--
-- account_id NULL — это не «сломанные данные», а штатный случай: форма работает
-- и без входа (жалоба «не могу войти» иначе не дошла бы до нас никогда).
-- ON DELETE SET NULL, а не CASCADE: аккаунт удаляют через 30 дней после
-- заявки, но сообщение о баге приложения переживает своего автора — теряется
-- связь с аккаунтом, а не сам факт проблемы.
--
-- email — снимок на момент отправки, а не JOIN к аккаунту: у анонима аккаунта
-- нет вовсе, а у авторизованного адрес может смениться или уехать при
-- анонимизации, и отвечать тогда будет некуда.
--
-- Технические поля (platform, os_version, app_version, build_number,
-- device_model, device_id, city_id) — отдельные колонки, а не JSONB: их состав
-- закрыт, по ним фильтруют («только iOS 17») и восстановить их задним числом
-- нельзя. Все nullable: старая сборка их не шлёт, и это не повод терять текст.
--
-- Гранты для роли api_server отдельно не нужны: схема support входит в шесть
-- схем миграции 157, а ALTER DEFAULT PRIVILEGES там покрывает новые таблицы.

BEGIN;

CREATE TABLE IF NOT EXISTS support.app_feedback (
    id           BIGSERIAL PRIMARY KEY,
    account_id   BIGINT REFERENCES customer.oauth_accounts(id) ON DELETE SET NULL,
    email        VARCHAR(255),
    body         TEXT NOT NULL,
    status       VARCHAR(16) NOT NULL DEFAULT 'new',
    platform     VARCHAR(16),
    os_version   VARCHAR(32),
    app_version  VARCHAR(32),
    build_number VARCHAR(32),
    device_model VARCHAR(64),
    device_id    VARCHAR(255),
    city_id      INT,
    resolved_at  TIMESTAMPTZ,
    resolved_by  INT REFERENCES mydb.users(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (status IN ('new', 'resolved'))
);

CREATE TABLE IF NOT EXISTS support.app_feedback_media (
    id            BIGSERIAL PRIMARY KEY,
    feedback_id   BIGINT NOT NULL REFERENCES support.app_feedback(id) ON DELETE CASCADE,
    url           TEXT NOT NULL,
    thumbnail_url TEXT,
    sort_order    INT NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Очередь разбора: «новые сверху». id DESC вместо created_at DESC — тот же
-- порядок (id монотонный), но индекс уже есть первичным ключом по колонке.
CREATE INDEX IF NOT EXISTS idx_app_feedback_status
    ON support.app_feedback(status, id DESC);

-- «Что ещё писал этот человек» — второй вопрос после «что сломалось».
CREATE INDEX IF NOT EXISTS idx_app_feedback_account
    ON support.app_feedback(account_id, id DESC)
    WHERE account_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_app_feedback_media_feedback
    ON support.app_feedback_media(feedback_id, sort_order);

COMMIT;
