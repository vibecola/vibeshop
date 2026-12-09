-- 001_initial_schema.sql
-- Базовая схема analytics-сервиса в БД `analytics`.
-- Forward-only: down-миграции не поддерживаются (откат — через откат образа).
--
-- ID сущностей и пользователей — целочисленные (PK в mydb это integer).
-- device_id — UUID установки приложения, шлётся всегда (и для анонимов).

-- Сырые события просмотров. Источник истины для отчётов.
CREATE TABLE IF NOT EXISTS view_events (
    id          BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity_type TEXT        NOT NULL
                CHECK (entity_type IN ('company', 'product', 'specialist', 'project')),
    entity_id   BIGINT      NOT NULL,
    device_id   UUID,                 -- ожидаем всегда; NULL не ломает COUNT(DISTINCT)
    user_id     BIGINT,               -- задан только для авторизованных
    occurred_at TIMESTAMPTZ NOT NULL, -- время события у продюсера (поле ts)
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_view_events_entity
    ON view_events (entity_type, entity_id);

CREATE INDEX IF NOT EXISTS idx_view_events_occurred_at
    ON view_events (occurred_at);

-- Дневной агрегат просмотров на сущность (для быстрых отчётов/графиков).
-- Уникальные считаются запросом из view_events (COUNT(DISTINCT device_id)).
CREATE TABLE IF NOT EXISTS view_daily (
    entity_type TEXT   NOT NULL,
    entity_id   BIGINT NOT NULL,
    day         DATE   NOT NULL,
    views       BIGINT NOT NULL DEFAULT 0,  -- все просмотры (авториз. + анон.)
    PRIMARY KEY (entity_type, entity_id, day)
);

CREATE INDEX IF NOT EXISTS idx_view_daily_day
    ON view_daily (day);
