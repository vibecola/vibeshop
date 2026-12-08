"""Выборка товаров для корзины и заказа (NEC-612).

Один запрос на расчёт корзины и на оформление: «доступен для заказа» означает
одно и то же в обеих ручках. Фильтры те же, что были в checkout.
"""

import asyncpg

ORDERABLE_PRODUCT_SQL = """
    SELECT p.id, pg.company_id, p.group_id, p.sku, p.name, p.price,
           p.old_price, p.discount_percent, p.description, p.unit,
           p.brand, p.about_product, p.equipment, p.warranty,
           p.extra_info, p.quantity, image.avatar_url,
           mydb.product_blago_promo(p.id, p.group_id, p.price, p.old_price) AS promo
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    JOIN mydb.companies c ON c.id = pg.company_id
    LEFT JOIN LATERAL (
        SELECT COALESCE(pi.thumbnail_url, pi.image_url) AS avatar_url
        FROM mydb.product_images pi
        WHERE pi.product_id = p.id
        ORDER BY pi.sort_order ASC NULLS LAST, pi.id ASC
        LIMIT 1
    ) image ON true
    WHERE p.id = ANY($1::int[])
      AND p.is_published = TRUE
      AND p.deleted_at IS NULL
      AND pg.deleted_at IS NULL
      -- Товар несопоставленной папки не на витрине — и купить
      -- его нельзя, даже зная id.
      AND pg.category_id IS NOT NULL
      AND c.is_published = TRUE
      AND c.is_verified = TRUE
      -- Аккаунт компании удалён: товары сняты с витрины, а
      -- заказ ей уже некому выполнять.
      AND NOT EXISTS (
          SELECT 1 FROM mydb.users u
          WHERE u.id = c.user_id AND u.deleted_at IS NOT NULL
      )
"""


async def fetch_orderable_products(conn: asyncpg.Connection, product_ids: list[int]) -> list[asyncpg.Record]:
    return await conn.fetch(ORDERABLE_PRODUCT_SQL, product_ids)
