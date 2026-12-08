-- migrations/164_feed_object_stats.sql
-- Признаки объектов для ленты (дизайн: docs/plans/2026-09-10-projects-feed-design.md).
--
-- Одна таблица на все типы объектов (project сейчас, product/video_post потом),
-- ключ (entity_type, entity_id). Отдельно от mydb.projects: цифры аналитики
-- обновляются каждый час и не должны трогать updated_at проекта и тянуть за
-- собой синхронизацию в Typesense.
--
-- Два независимых блока колонок, пишутся разными циклами:
--   quality_*  — балл заполненности (при правке объекта + раз в сутки);
--   *_30d      — показы/открытия за 30 дней из сервиса аналитики (раз в час).
-- Отсутствие строки = объект «пустой и холодный»: попадёт в слот исследования,
-- ночной пересчёт строку заполнит.
CREATE TABLE IF NOT EXISTS mydb.feed_object_stats (
    entity_type        text          NOT NULL,
    entity_id          integer       NOT NULL,
    quality_score      numeric(5, 2) NOT NULL DEFAULT 0,
    quality_breakdown  jsonb         NOT NULL DEFAULT '{}'::jsonb,
    quality_version    integer       NOT NULL DEFAULT 0,
    quality_updated_at timestamptz,
    impressions_30d    integer       NOT NULL DEFAULT 0,
    views_30d          integer       NOT NULL DEFAULT 0,
    stats_updated_at   timestamptz,
    PRIMARY KEY (entity_type, entity_id)
);
