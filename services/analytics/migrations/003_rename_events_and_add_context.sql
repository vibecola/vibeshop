-- 003_rename_events_and_add_context.sql
-- Forward-only.
--
-- 1. Переименовываем view_events → events.
--    Таблица хранит не только просмотры: с 002 там contacts_click, теперь
--    добавляются favorite_added/removed и add_to_cart/remove_from_cart.
--    Имя "view_events" вводило в заблуждение. view_daily НЕ трогаем — это
--    дневной агрегат ТОЛЬКО просмотров, его имя корректно.
--
-- 2. Расширяем CHECK на action: + favorite_added, favorite_removed,
--    add_to_cart, remove_from_cart.
--
-- 3. Добавляем поля контекста (факты события, НЕ выводимые по entity_id):
--      source     — отдельной колонкой: сквозное поле (view/favorite/cart),
--                   hot-path для воронок и группировок;
--      attributes — JSONB для специфики конкретного action (детали
--                   contacts_click и любых будущих действий) — разреженно,
--                   без ALTER TABLE на каждый новый тип события.
--
-- 4. Индекс для воронок по source.
--
-- favorite_*/cart_* остаются raw-only — считаются из events на чтении (как
-- contacts_click). Отдельной *_daily-таблицы под них не вводим: их объём
-- несопоставим с потоком просмотров, дневной агрегат пока не нужен.

BEGIN;

-- ============================================================
-- 1. Переименование таблицы и связанных объектов
--    (RENAME TABLE не переименовывает индексы/констрейнты — делаем явно).
-- ============================================================

ALTER TABLE view_events RENAME TO events;

ALTER INDEX view_events_pkey            RENAME TO events_pkey;
ALTER INDEX idx_view_events_entity      RENAME TO idx_events_entity;
ALTER INDEX idx_view_events_occurred_at RENAME TO idx_events_occurred_at;
ALTER INDEX idx_view_events_action      RENAME TO idx_events_action;

-- IDENTITY-секвенция id тоже сохраняет старое имя при RENAME TABLE.
ALTER SEQUENCE view_events_id_seq RENAME TO events_id_seq;

ALTER TABLE events
    RENAME CONSTRAINT view_events_entity_type_check TO events_entity_type_check;

-- ============================================================
-- 2. Расширение CHECK constraint на action
-- ============================================================

ALTER TABLE events DROP CONSTRAINT view_events_action_check;

ALTER TABLE events
    ADD CONSTRAINT events_action_check
        CHECK (action IN (
            'view',
            'contacts_click',
            'favorite_added',
            'favorite_removed',
            'add_to_cart',
            'remove_from_cart'
        ));

-- ============================================================
-- 3. Поля контекста: source (колонка) + attributes (JSONB)
--
-- source — отдельной колонкой, т.к.:
--   * сквозное (view/favorite/cart), высокий fill-rate;
--   * участвует в WHERE/GROUP BY воронок — B-tree по колонке быстрее GIN;
--   * читаемость: source = 'catalog' вместо attributes->>'source'.
--
-- attributes — JSONB, т.к. детали специфичны для action и разрежены:
--   * contacts_click: contact_method (phone/email/website/messenger/social/map),
--     contact_action (reveal/call/copy/open), related_entity_type/id;
--   * будущие действия складывают свою специфику сюда же без ALTER TABLE;
--   * NULL/отсутствует у подавляющего большинства строк (доминируют view).
--
-- ПРАВИЛО: в attributes — ТОЛЬКО невыводимые факты события. Никогда не класть
-- сюда атрибуты сущности, которые смотрятся по entity_id (цена, промо-статус,
-- название, категория) — это убьёт нормализацию. Валидацию значений делает
-- продюсер (pydantic в роутере api-server); БД хранит как есть.
-- ============================================================

-- source: откуда пришёл пользователь (catalog/search/feed/favorites/cart/
-- banner/deep_link/…). Открытый список — CHECK не ставим.
ALTER TABLE events ADD COLUMN source TEXT;

-- attributes: специфика конкретного action (см. правило выше).
-- Пример contacts_click: {"contact_method":"email","contact_action":"copy",
--                          "related_entity_type":"product","related_entity_id":101}
ALTER TABLE events ADD COLUMN attributes JSONB;

-- ============================================================
-- 4. Индекс для воронок по source
--
-- Запросы по attributes (напр. contact_method) сначала сужаются по
-- (entity_type, entity_id, action) индексом из 002 — этого достаточно для
-- низкочастотного contacts_click. GIN/expression-индекс по attributes
-- добавим позже, только если профайл покажет необходимость.
-- ============================================================

-- Воронки «сущность + действие + источник», напр. catalog → contacts_click.
-- partial: только строки, где source задан.
CREATE INDEX idx_events_entity_action_source
    ON events (entity_type, entity_id, action, source)
    WHERE source IS NOT NULL;

COMMIT;
