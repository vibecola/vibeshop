-- 004_video_post_views.sql
-- Forward-only.
--
-- Видео-просмотры въезжают в существующий конвейер (Redis Stream → воркер →
-- events/view_daily), а не в отдельную подсистему: сущность та же «просмотр»,
-- отличается только тем, что у видео есть длительность и досмотренность.
--
-- 1. entity_type += 'video_post', action += 'video_view'.
--
--    Отдельный action, а не общий 'view': у видео просмотр засчитывается по
--    правилу (3 секунды либо 50% для роликов короче 6 с), а не по факту
--    открытия карточки. Смешав их в 'view', мы бы получили метрику, которая
--    для товара значит «открыл», а для видео «досмотрел» — несравнимо.
--
-- 2. event_id — ключ дедупликации, ПРИХОДИТ ОТ КЛИЕНТА.
--
--    Приложение копит сессии просмотра и шлёт их пачкой; пачка ретраится при
--    обрыве сети, и без общего ключа ретрай накрутил бы счётчик. UUID генерит
--    клиент, потому что только он знает, что это та же сессия, а не новая.
--    NULL разрешён: у старых событий (product/company view) его нет и не будет.
--
-- 3. counted / weight — решение антинакрутки, принятое ПРОДЮСЕРОМ.
--
--    Часовой кап и бюджет реального времени считаются в api-server (там Redis
--    и сессия), сюда приезжает готовый вердикт и замораживается в строке.
--    Пересчитывать его на чтении нельзя: правила будут меняться, а исторические
--    строки обязаны сохранить тот смысл, с которым их записали.
--
-- 4. view_daily += weighted_views / watch_time_ms / completions.
--
--    Два счётчика намеренно: views (витрина, показывается в приложении,
--    считается либерально) и weighted_views (двигает ленту, считается строго —
--    сумма weight только по counted-строкам). Разделять их надо сразу: задним
--    числом историю на два счётчика не разложить.
--
-- Специфика видео (watched_ms, duration_ms, loops, completed) едет в
-- attributes JSONB по правилу из 003 — это невыводимые факты события, и
-- отдельные колонки ради одного entity_type схему бы перекосили. Исключение —
-- watch_time_ms в дневном агрегате: сумма нужна на чтении постоянно, и
-- SUM((attributes->>'watched_ms')::bigint) по сырью на каждый отчёт — лишняя
-- работа, которую агрегат делает один раз при записи.

BEGIN;

-- ============================================================
-- 1. Расширение допустимых значений
-- ============================================================

ALTER TABLE events DROP CONSTRAINT events_entity_type_check;

ALTER TABLE events
    ADD CONSTRAINT events_entity_type_check
        CHECK (entity_type IN (
            'company',
            'product',
            'specialist',
            'project',
            'video_post'
        ));

ALTER TABLE events DROP CONSTRAINT events_action_check;

ALTER TABLE events
    ADD CONSTRAINT events_action_check
        CHECK (action IN (
            'view',
            'video_view',
            'contacts_click',
            'favorite_added',
            'favorite_removed',
            'add_to_cart',
            'remove_from_cart'
        ));

-- ============================================================
-- 2. Дедупликация ретраев
-- ============================================================

ALTER TABLE events ADD COLUMN event_id UUID;

-- Partial UNIQUE: у событий без event_id (весь исторический поток product/
-- company view) ограничение не должно требовать уникальности NULL-ов и не
-- должно занимать место в индексе.
CREATE UNIQUE INDEX idx_events_event_id
    ON events (event_id)
    WHERE event_id IS NOT NULL;

-- ============================================================
-- 3. Вердикт антинакрутки
-- ============================================================

-- counted = false: событие сохраняется (watch time автора и разбор накрутки
-- нужны целиком), но в счётчики не идёт. DEFAULT true — старые строки и
-- события других типов зачитываются как раньше.
ALTER TABLE events ADD COLUMN counted BOOLEAN NOT NULL DEFAULT true;

-- Вес зрителя по «якорю»: авторизованный аккаунт 1.0, голое устройство 0.2,
-- аноним 0. Идёт только в weighted_views.
ALTER TABLE events ADD COLUMN weight REAL NOT NULL DEFAULT 1;

-- Разбор накрутки: «покажи зачтённые просмотры этого видео за период».
CREATE INDEX idx_events_video_counted
    ON events (entity_id, occurred_at)
    WHERE entity_type = 'video_post' AND counted;

-- ============================================================
-- 4. Дневной агрегат
-- ============================================================

-- Для не-видео сущностей эти колонки остаются нулями: watch time и
-- досмотренность у карточки товара смысла не имеют.
ALTER TABLE view_daily ADD COLUMN weighted_views DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE view_daily ADD COLUMN watch_time_ms  BIGINT           NOT NULL DEFAULT 0;
ALTER TABLE view_daily ADD COLUMN completions    BIGINT           NOT NULL DEFAULT 0;

COMMIT;
