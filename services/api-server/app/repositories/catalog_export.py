"""SQL выгрузки каталога компании в официальный шаблон.

Файл собирает catalog-importer — шаблон живёт там, и вторая его копия здесь
разошлась бы с первой. Отсюда он забирает строки товаров постранично.
"""

import json

import asyncpg

# Область выгрузки. `$2` — выбранные категории вместе с подкатегориями
# (NULL — все категории), `$3` — брать ли товары без категории.
_SCOPE_SQL = """
    WITH RECURSIVE scope(id) AS (
        SELECT id FROM mydb.categories WHERE id = ANY($2::int[])
        UNION
        SELECT c.id FROM mydb.categories c JOIN scope s ON c.parent_id = s.id
    )
"""

_FILTER_SQL = """
      FROM mydb.products p
      JOIN mydb.productgroup pg ON pg.id = p.group_id
     WHERE pg.company_id = $1
       AND p.deleted_at IS NULL
       AND pg.deleted_at IS NULL
       AND (
             (pg.category_id IS NULL AND $3::bool)
          OR (pg.category_id IS NOT NULL
              AND ($2::int[] IS NULL OR pg.category_id IN (SELECT id FROM scope)))
       )
"""

_PAGE_SQL = (
    _SCOPE_SQL
    + """
    SELECT p.id, p.sku, p.name, p.price, p.old_price, p.quantity, p.unit, p.brand,
           p.is_custom, p.is_published, p.about_product, p.equipment, p.warranty,
           p.extra_info, p.description,
           pg.id AS group_id, pg.import_group_key, pg.category_id,
           pg.category_source, pg.source_category_norm,
           (SELECT count(*) FROM mydb.products p2
             WHERE p2.group_id = pg.id AND p2.deleted_at IS NULL) AS group_size,
           COALESCE(
               (SELECT array_agg(pi.image_url ORDER BY pi.sort_order ASC NULLS LAST, pi.id)
                  FROM mydb.product_images pi
                 WHERE pi.product_id = p.id),
               '{}'::text[]
           ) AS images,
           COALESCE(
               (SELECT json_agg(json_build_object(
                           'name', a.name,
                           'value', av.display_value,
                           'axis', EXISTS (
                               SELECT 1 FROM mydb.productgroup_variation_attributes x
                                WHERE x.productgroup_id = pg.id AND x.attribute_id = a.id
                           ))
                       ORDER BY pa.sort_order, pa.id)
                  FROM mydb.product_attributes pa
                  JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
                  JOIN mydb.attributes a ON a.id = av.attribute_id
                 WHERE pa.product_id = p.id),
               '[]'::json
           ) AS attributes
    """
    + _FILTER_SQL
    + """
       AND p.id > $4
     ORDER BY p.id
     LIMIT $5
    """
)

_COUNT_SQL = _SCOPE_SQL + "SELECT count(*)" + _FILTER_SQL

# Без артикула товар в файл не попадает: загрузить его обратно нечем, импорт
# сопоставляет строки с товарами по артикулу и завёл бы дубль.
_CATEGORY_COUNTS_SQL = """
    SELECT pg.category_id, count(*)::int AS products,
           count(*) FILTER (WHERE coalesce(p.sku, '') = '')::int AS without_sku
      FROM mydb.products p
      JOIN mydb.productgroup pg ON pg.id = p.group_id
     WHERE pg.company_id = $1
       AND p.deleted_at IS NULL
       AND pg.deleted_at IS NULL
     GROUP BY pg.category_id
"""


class CatalogExportRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def page(
        self,
        company_id: int,
        category_ids: list[int] | None,
        include_uncategorized: bool,
        after_id: int,
        limit: int,
    ) -> list[dict]:
        rows = await self.pool.fetch(
            _PAGE_SQL, company_id, category_ids, include_uncategorized, after_id, limit
        )
        result = []
        for row in rows:
            item = dict(row)
            item["images"] = list(item["images"] or [])
            attributes = item["attributes"]
            item["attributes"] = json.loads(attributes) if isinstance(attributes, str) else attributes
            result.append(item)
        return result

    async def count(
        self, company_id: int, category_ids: list[int] | None, include_uncategorized: bool
    ) -> int:
        return await self.pool.fetchval(_COUNT_SQL, company_id, category_ids, include_uncategorized)

    async def category_counts(self, company_id: int) -> dict[int | None, tuple[int, int]]:
        """``{категория: (товаров, из них без артикула)}``; ``None`` — без категории."""
        rows = await self.pool.fetch(_CATEGORY_COUNTS_SQL, company_id)
        return {row["category_id"]: (row["products"], row["without_sku"]) for row in rows}
