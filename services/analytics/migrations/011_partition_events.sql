-- 011_partition_events.sql
-- Forward-only.
--
-- events становится партиционированной по месяцам (RANGE по occurred_at).
--
-- Зачем: сырьё не нужно вечно, а удалять его из обычной таблицы дорого —
-- DELETE проходит миллионы строк, пишет каждую в WAL и оставляет работу
-- вакууму, причём место возвращается не сразу. У партиции удаление это DROP
-- куска, то есть операция с каталогом. Побочно ускоряются запросы по свежим
-- данным: старые куски планировщик даже не открывает.
--
-- Делается СЕЙЧАС, пока таблица маленькая (десятки строк на деве, немного на
-- проде). Копирование внутри одной транзакции держит ACCESS EXCLUSIVE на время
-- переноса — на миллионах строк это была бы многоминутная остановка приёма, и
-- пришлось бы городить перенос с двойной записью.
--
-- Месяц, а не день: по дням это 365 партиций в год, и планировщик просматривает
-- их все на каждом запросе. По месяцам — двенадцать, а хранение кварталами на
-- них ложится ровно.
--
-- ============================================================
-- Что меняется в схеме и почему
-- ============================================================
--
-- 1. PRIMARY KEY (id) → PRIMARY KEY (id, occurred_at).
--    Уникальность на партиционированной таблице обязана включать ключ
--    партиционирования — иначе Postgres пришлось бы проверять её по всем
--    кускам сразу. Проверено на живой БД: без occurred_at команда отвергается
--    (SQLSTATE 0A000).
--
-- 2. idx_events_event_id: UNIQUE (event_id) WHERE event_id IS NOT NULL
--                       → UNIQUE (event_id, occurred_at) WHERE event_id IS NOT NULL
--    По той же причине. Частичность сохраняется (PostgreSQL 18 её на
--    партиционированных таблицах разрешает) — события без event_id, а это весь
--    поток обычных просмотров, в индекс по-прежнему не попадают.
--
--    СЛЕДСТВИЕ, о котором надо помнить: дедупликация ретраев теперь идёт по
--    паре (event_id, occurred_at), а не по одному event_id. Для клиента это
--    ничего не меняет — occurred_at берётся из started_at, который лежит в
--    памяти клиента и при ретрае не меняется, — но «тот же event_id с другим
--    временем» перестал отсекаться. Чужих дублей это не пропускает: id
--    генерится клиентом случайно.
--
--    Соответственно ON CONFLICT в воркере тоже стал парным.
--
-- 3. id остаётся GENERATED ALWAYS AS IDENTITY. Последовательность у новой
--    таблицы своя, поэтому после копирования она перематывается на max(id) —
--    иначе первые же вставки упёрлись бы в существующие значения.
--
-- Все остальные индексы и CHECK'и переносятся один в один. На партиционированной
-- таблице индекс создаётся на родителе и автоматически появляется у каждого
-- куска, включая будущие.
--
-- ============================================================
-- Обслуживание
-- ============================================================
--
-- Здесь создаются куски, покрывающие уже имеющиеся данные, текущий месяц и
-- ближайшие месяцы вперёд. Дальше их заводит и удаляет воркер
-- (internal/partitions, суточный проход) — миграция для этого не годится: она
-- выполняется только на деплое, а не деплоились полтора месяца — партиции
-- кончились.
--
-- DEFAULT-партиция — страховка на случай, если обслуживание сломалось:
-- вставка не должна падать НИКОГДА. Попадание строк туда означает аварию и
-- логируется воркером; разбирать её придётся вручную, потому что присоединить
-- перекрывающий кусок при непустом DEFAULT нельзя.

BEGIN;

-- ------------------------------------------------------------
-- 1. Новая таблица
-- ------------------------------------------------------------

ALTER TABLE events RENAME TO events_unpartitioned;

-- Индексы переезжают вместе с таблицей и заняли бы имена, нужные новой.
ALTER INDEX events_pkey                     RENAME TO events_unpartitioned_pkey;
ALTER INDEX idx_events_entity               RENAME TO idx_events_unpartitioned_entity;
ALTER INDEX idx_events_occurred_at          RENAME TO idx_events_unpartitioned_occurred_at;
ALTER INDEX idx_events_action               RENAME TO idx_events_unpartitioned_action;
ALTER INDEX idx_events_entity_action_source RENAME TO idx_events_unpartitioned_entity_action_source;
ALTER INDEX idx_events_event_id             RENAME TO idx_events_unpartitioned_event_id;
ALTER INDEX idx_events_video_counted        RENAME TO idx_events_unpartitioned_video_counted;
ALTER INDEX idx_events_article_read         RENAME TO idx_events_unpartitioned_article_read;

CREATE TABLE events (
    id          BIGINT      GENERATED ALWAYS AS IDENTITY,
    entity_type TEXT        NOT NULL,
    entity_id   BIGINT      NOT NULL,
    device_id   UUID,
    user_id     BIGINT,
    occurred_at TIMESTAMPTZ NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    action      TEXT        NOT NULL DEFAULT 'view',
    source      TEXT,
    attributes  JSONB,
    event_id    UUID,
    counted     BOOLEAN     NOT NULL DEFAULT true,
    weight      REAL        NOT NULL DEFAULT 1,
    engagement  REAL        NOT NULL DEFAULT 1,

    CONSTRAINT events_pkey PRIMARY KEY (id, occurred_at),
    CONSTRAINT events_entity_type_check CHECK (entity_type IN (
        'company', 'product', 'specialist', 'project', 'video_post', 'article'
    )),
    CONSTRAINT events_action_check CHECK (action IN (
        'view', 'video_view', 'impression', 'article_read',
        'contacts_click', 'favorite_added', 'favorite_removed',
        'add_to_cart', 'remove_from_cart'
    ))
) PARTITION BY RANGE (occurred_at);

-- ------------------------------------------------------------
-- 2. Куски под имеющиеся данные и ближайшее будущее
-- ------------------------------------------------------------

CREATE TABLE events_default PARTITION OF events DEFAULT;

DO $$
DECLARE
    -- От самого старого события (или от текущего месяца, если таблица пуста)
    -- и на три месяца вперёд. Дальше эту работу продолжает воркер.
    cur  DATE := date_trunc('month', COALESCE(
              (SELECT min(occurred_at) FROM events_unpartitioned), now()))::date;
    last DATE := (date_trunc('month', now()) + interval '3 months')::date;
BEGIN
    WHILE cur < last LOOP
        EXECUTE format(
            'CREATE TABLE IF NOT EXISTS %I PARTITION OF events FOR VALUES FROM (%L) TO (%L)',
            'events_' || to_char(cur, 'YYYY_MM'),
            cur,
            (cur + interval '1 month')::date
        );
        cur := (cur + interval '1 month')::date;
    END LOOP;
END $$;

-- ------------------------------------------------------------
-- 3. Перенос данных
-- ------------------------------------------------------------

-- OVERRIDING SYSTEM VALUE — id колонка GENERATED ALWAYS, а исторические
-- значения обязаны сохраниться: на них ничто не ссылается, но менять id строк
-- при переезде значит терять возможность сверить перенос.
INSERT INTO events (id, entity_type, entity_id, device_id, user_id, occurred_at,
                    created_at, action, source, attributes, event_id,
                    counted, weight, engagement)
OVERRIDING SYSTEM VALUE
SELECT id, entity_type, entity_id, device_id, user_id, occurred_at,
       created_at, action, source, attributes, event_id,
       counted, weight, engagement
FROM events_unpartitioned;

-- Своя последовательность новой таблицы ничего не знает о перенесённых id.
SELECT setval(pg_get_serial_sequence('events', 'id'),
              GREATEST((SELECT COALESCE(max(id), 0) FROM events), 1));

DROP TABLE events_unpartitioned;

-- ------------------------------------------------------------
-- 4. Индексы
-- ------------------------------------------------------------

-- Создаются на родителе — попадают в каждый существующий и будущий кусок.
CREATE INDEX idx_events_entity
    ON events (entity_type, entity_id);
CREATE INDEX idx_events_occurred_at
    ON events (occurred_at);
CREATE INDEX idx_events_action
    ON events (entity_type, entity_id, action);
CREATE INDEX idx_events_entity_action_source
    ON events (entity_type, entity_id, action, source)
    WHERE source IS NOT NULL;
CREATE INDEX idx_events_video_counted
    ON events (entity_id, occurred_at)
    WHERE entity_type = 'video_post' AND counted;
CREATE INDEX idx_events_article_read
    ON events (entity_id, occurred_at)
    WHERE entity_type = 'article' AND action = 'article_read';

-- Дедупликация ретраев. occurred_at добавлен вынужденно (ключ партиционирования),
-- частичность сохранена — весь поток событий без event_id мимо индекса.
CREATE UNIQUE INDEX idx_events_event_id
    ON events (event_id, occurred_at)
    WHERE event_id IS NOT NULL;

COMMIT;
