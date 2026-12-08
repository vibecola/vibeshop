-- Корзина за 30 дней: вторая ставка воронки в балле товара
-- (дизайн: docs/plans/2026-09-10-products-feed-design.md).
--
-- Отдельная колонка рядом с impressions_30d/views_30d, а не новая таблица:
-- пишется тем же часовым циклом из того же ответа аналитики — отчёт `top`
-- отдаёт add_to_cart вместе с card_impressions и views. У проектов остаётся
-- нулём: корзины у проекта нет, и это честный ноль, а не отсутствие данных.
ALTER TABLE mydb.feed_object_stats
    ADD COLUMN IF NOT EXISTS cart_30d integer NOT NULL DEFAULT 0;
