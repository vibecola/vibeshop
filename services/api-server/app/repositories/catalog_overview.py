"""SQL обзора каталога и балла товара.

Товар ветки — опубликованный живой товар, чья группа лежит в поддереве
категории. Это не то же самое множество, что дерево админки считает числом
«N тов.» (CategoryRepository.get_product_counts): обзор дополнительно снимает
товары из групп, чья категория удалена мягко (pg.deleted_at), а дерево — нет.
Числа могут разойтись ровно на такие товары.

Оценённый — тот, у кого прошёл проход балла (upsert_quality пишет
quality_updated_at). Строка в mydb.feed_object_stats у товара может быть и без
этого: часовой проход статистики (upsert_stats_many) заводит её только ради
impressions/views/cart, а балл и quality_updated_at остаются в значениях по
умолчанию (0, NULL). Такая строка не делает товар оценённым — только счётчики
внимания (показы, открытия, добавления в корзину) берутся из любой строки.
"""
from __future__ import annotations

import json

import asyncpg

# Поддерево категории. Без $1 — все категории: рекурсия не запускается, а
# UNION снимает повторы.
_BRANCH_CTE = """
    WITH RECURSIVE branch AS (
        SELECT id FROM mydb.categories WHERE $1::int IS NULL OR id = $1::int
        UNION
        SELECT c.id FROM mydb.categories c
        JOIN branch b ON c.parent_id = b.id
        WHERE $1::int IS NOT NULL
    )
"""

# Опубликованный живой товар живой (не удалённой) группы. Общее условие для
# _ITEMS и _BRANCH_QUALITY_SQL, чтобы оно не разъезжалось между ними.
_LIVE_PUBLISHED = """
          p.is_published
      AND p.deleted_at IS NULL
      AND pg.deleted_at IS NULL
"""

_ITEMS = f"""
    items AS (
        SELECT pg.company_id,
               p.price::float8                        AS price,
               fs.quality_updated_at IS NOT NULL      AS rated,
               fs.quality_score::float8               AS score,
               fs.quality_breakdown                   AS breakdown,
               COALESCE(fs.impressions_30d, 0)        AS impressions,
               COALESCE(fs.views_30d, 0)              AS views,
               COALESCE(fs.cart_30d, 0)               AS cart
        FROM mydb.products p
        JOIN mydb.productgroup pg ON pg.id = p.group_id
        JOIN branch b ON b.id = pg.category_id
        LEFT JOIN mydb.feed_object_stats fs
               ON fs.entity_type = 'product' AND fs.entity_id = p.id
        WHERE {_LIVE_PUBLISHED}
    )
"""


def _part(key: str) -> str:
    return f"COALESCE((i.breakdown ->> '{key}')::float8, 0)"


_COMPANIES_SQL = f"""
    {_BRANCH_CTE}, {_ITEMS}
    SELECT i.company_id,
           COALESCE(c.name, 'Компания ' || i.company_id)                      AS name,
           count(*)::int                                                      AS products,
           count(*) FILTER (WHERE i.rated)::int                               AS rated_products,
           sum(i.score) FILTER (WHERE i.rated)                                AS quality_sum,
           min(i.price) FILTER (WHERE i.price > 0)                            AS price_min,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY i.price)
               FILTER (WHERE i.price > 0)                                     AS price_median,
           max(i.price) FILTER (WHERE i.price > 0)                            AS price_max,
           sum(i.impressions)::int                                            AS impressions,
           sum(i.views)::int                                                  AS views,
           sum(i.cart)::int                                                   AS cart,
           count(*) FILTER (WHERE i.rated AND {_part('description')} = 0)::int AS gap_no_description,
           count(*) FILTER (WHERE i.rated AND {_part('images')} <= $2)::int    AS gap_few_images,
           count(*) FILTER (WHERE i.rated AND {_part('attributes')} = 0)::int  AS gap_no_attributes,
           count(*) FILTER (WHERE i.rated AND {_part('brand')} = 0)::int       AS gap_no_brand,
           count(*) FILTER (WHERE i.rated AND {_part('price')} = 0)::int       AS gap_no_price
    FROM items i
    LEFT JOIN mydb.companies c ON c.id = i.company_id
    GROUP BY i.company_id, c.name
    ORDER BY products DESC, i.company_id
"""

_BRANCH_QUALITY_SQL = f"""
    {_BRANCH_CTE}
    SELECT avg(fs.quality_score)::float8 AS average,
           count(fs.entity_id)::int      AS rated_products
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    JOIN branch b ON b.id = pg.category_id
    JOIN mydb.feed_object_stats fs
      ON fs.entity_type = 'product' AND fs.entity_id = p.id
     AND fs.quality_updated_at IS NOT NULL
    WHERE {_LIVE_PUBLISHED}
"""

# Путь от корня. Глубина ограничена: цикл в данных не должен вешать запрос.
_PATH_SQL = """
    WITH RECURSIVE up AS (
        SELECT id, name, parent_id, 0 AS depth FROM mydb.categories WHERE id = $1
        UNION ALL
        SELECT c.id, c.name, c.parent_id, up.depth + 1
        FROM mydb.categories c JOIN up ON c.id = up.parent_id
        WHERE up.depth < 32
    )
    SELECT name FROM up ORDER BY depth DESC
"""

_PRODUCT_QUALITY_SQL = """
    SELECT pg.category_id,
           cat.name                          AS category_name,
           fs.quality_updated_at IS NOT NULL AS rated,
           fs.quality_score::float8          AS score,
           fs.quality_breakdown              AS breakdown,
           fs.quality_version                AS version,
           fs.quality_updated_at             AS updated_at
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    LEFT JOIN mydb.categories cat ON cat.id = pg.category_id
    LEFT JOIN mydb.feed_object_stats fs
           ON fs.entity_type = 'product' AND fs.entity_id = p.id
    -- p.is_published не проверяется намеренно: админ смотрит балл и черновиков.
    WHERE p.id = $1
      AND p.deleted_at IS NULL
      AND pg.deleted_at IS NULL
"""


def _as_dict(value) -> dict | None:
    """jsonb приезжает словарём из пула приложения и строкой из пула без кодека."""
    if value is None:
        return None
    if isinstance(value, (str, bytes, bytearray)):
        return json.loads(value)
    return dict(value)


class CatalogOverviewRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_company_rows(self, category_id: int | None, one_image_points: float) -> list[dict]:
        rows = await self.pool.fetch(_COMPANIES_SQL, category_id, one_image_points)
        return [dict(r) for r in rows]

    async def get_category_path(self, category_id: int) -> list[str] | None:
        rows = await self.pool.fetch(_PATH_SQL, category_id)
        return [r["name"] for r in rows] or None

    async def get_branch_quality(self, category_id: int) -> dict:
        row = await self.pool.fetchrow(_BRANCH_QUALITY_SQL, category_id)
        return {"average": row["average"], "rated_products": int(row["rated_products"])}

    async def get_product_quality_row(self, product_id: int) -> dict | None:
        row = await self.pool.fetchrow(_PRODUCT_QUALITY_SQL, product_id)
        if row is None:
            return None
        result = dict(row)
        result["breakdown"] = _as_dict(result["breakdown"])
        return result
