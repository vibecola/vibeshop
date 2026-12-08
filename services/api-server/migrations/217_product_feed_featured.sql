-- 217: товары, которые компания сама выбрала для ленты каталога.
--
-- Лента товаров (services/feed/company_layout.py) открывается одним товаром
-- каждой компании: сначала компании с priority_rank по его порядку, потом
-- остальные. Этот товар компания выбирает сама — отмеченные здесь, — а если
-- ничего не отмечено (или отмеченного нет в открытом разделе), берётся
-- случайный товар компании от сида ленты.
--
-- Время, а не флаг: при замене выбора старые отметки снимаются одним UPDATE,
-- а «когда выбрали» пригодится, если лимит на компанию придётся сокращать.
-- Сколько отметок держит компания, решает API (FEED_FEATURED_MAX_PER_COMPANY),
-- не схема.

ALTER TABLE mydb.products
    ADD COLUMN IF NOT EXISTS feed_featured_at timestamptz;

COMMENT ON COLUMN mydb.products.feed_featured_at IS
    'Товар выбран компанией для первого показа в ленте каталога (NULL — не выбран). Задаётся через PUT /companies/me/feed-featured.';

CREATE INDEX IF NOT EXISTS idx_products_feed_featured
    ON mydb.products (feed_featured_at)
    WHERE feed_featured_at IS NOT NULL;
