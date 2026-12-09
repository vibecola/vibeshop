-- 002_add_action.sql
-- Добавляет колонку action в view_events для различия типов событий
-- (просмотр страницы vs клик по контактам и т.п.).
-- Forward-only.

ALTER TABLE view_events
    ADD COLUMN action TEXT NOT NULL DEFAULT 'view'
    CHECK (action IN ('view', 'contacts_click'));

-- Составной индекс: быстрый запрос «сколько кликов по контактам у сущности»
CREATE INDEX idx_view_events_action
    ON view_events (entity_type, entity_id, action);
