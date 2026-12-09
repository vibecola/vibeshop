-- 006_article_views.sql
-- Forward-only.
--
-- entity_type += 'article'. Просмотры статей въезжают в существующий конвейер
-- (Redis Stream analytics:article_view → воркер → events/view_daily), а не в
-- отдельную подсистему: сущность та же «открыл карточку», и action тот же `view`.
--
-- Именно `view`, а НЕ отдельный action (как `video_view` у видео): у статьи
-- открытие — это открытие, ровно как у товара, и метрики сравнимы. Отдельный
-- action понадобится тогда, когда появится дочитывание — там просмотр будет
-- значить «дошёл до N-го блока», то есть уже другую величину, и мешать её с
-- открытием нельзя. Пока такого события нет.
--
-- Новых колонок нет и не нужно: device_id, user_id, source и attributes у статьи
-- ровно те же, что у остальных сущностей. У `mydb.articles` при этом остаётся
-- собственный `views_count`, который инкрементит api-server в
-- get_published_article — это витрина (её показывает приложение и по ней сортирует
-- Typesense), и она НЕ является тем же числом: аналитика считает открытия из
-- приложения с разбивкой по дням и зрителям, а views_count — все обращения к
-- ручке, включая веб и внешних читателей по share-ссылке. Сходиться они не должны.

BEGIN;

ALTER TABLE events DROP CONSTRAINT events_entity_type_check;

ALTER TABLE events
    ADD CONSTRAINT events_entity_type_check
        CHECK (entity_type IN (
            'company',
            'product',
            'specialist',
            'project',
            'video_post',
            'article'
        ));

COMMIT;
