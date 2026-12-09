-- 014_add_share_action.sql
-- Forward-only.
--
-- Добавляет action='share' — поделились сущностью (товар, компания,
-- специалист, проект, статья, видео). Один action на все entity_type: канал
-- (мессенджер / копирование ссылки / системный шэринг) едет в attributes,
-- как contact_method у contacts_click, а не отдельным action.
--
-- Отдельного *_daily-агрегата не заводим по той же причине, что у
-- contacts_click/favorite_*/cart_*: попадает только в action_daily (её PRIMARY
-- KEY уже включает action, ALTER не нужен — там TEXT без CHECK), объём
-- несопоставим с потоком просмотров.
--
-- entity_type для share не сужается относительно events_entity_type_check —
-- video_post там уже разрешён с миграции 011.

BEGIN;

ALTER TABLE events DROP CONSTRAINT events_action_check;

ALTER TABLE events
    ADD CONSTRAINT events_action_check
        CHECK (action IN (
            'view',
            'video_view',
            'impression',
            'article_read',
            'contacts_click',
            'favorite_added',
            'favorite_removed',
            'add_to_cart',
            'remove_from_cart',
            'checkout_started',
            'order_created',
            'share'
        ));

COMMIT;
