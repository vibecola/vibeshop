"""SQL раскладки товаров папки поставщика по полкам.

Пометка `category_source` (миграция 170): запись человеком ставит 'manual', возврат
к папке — 'import'. Импорт затирает только 'import'.
"""

import asyncpg

_FOLDER_GROUPS_SQL = """
    SELECT pg.id AS group_id,
           pg.category_id,
           pg.category_source,
           first.name,
           first.thumbnail_url,
           (SELECT count(*) FROM mydb.products p2
             WHERE p2.group_id = pg.id AND p2.deleted_at IS NULL) AS products
      FROM mydb.productgroup pg
      JOIN LATERAL (
            SELECT p.name,
                   (SELECT COALESCE(pi.thumbnail_url, pi.image_url)
                      FROM mydb.product_images pi
                     WHERE pi.product_id = p.id
                     ORDER BY pi.sort_order ASC NULLS LAST, pi.id ASC
                     LIMIT 1) AS thumbnail_url
              FROM mydb.products p
             WHERE p.group_id = pg.id AND p.deleted_at IS NULL
             ORDER BY p.id
             LIMIT 1
      ) first ON TRUE
     WHERE pg.company_id = $1
       AND pg.source_category_norm = $2
       AND pg.deleted_at IS NULL
     ORDER BY first.name, pg.id
"""

_LEAF_PRODUCT_NAMES_SQL = """
    SELECT pg.category_id, p.name
      FROM mydb.productgroup pg
      JOIN mydb.products p ON p.group_id = pg.id AND p.deleted_at IS NULL
     WHERE pg.category_id = ANY($1::int[])
       AND pg.deleted_at IS NULL
"""

_OWNED_SQL = """
    SELECT count(*) FROM mydb.productgroup
     WHERE company_id = $1 AND id = ANY($2::int[]) AND deleted_at IS NULL
"""

_PLACE_SQL = """
    UPDATE mydb.productgroup
       SET category_id = $3, category_source = 'manual', updated_at = now()
     WHERE company_id = $1 AND id = ANY($2::int[]) AND deleted_at IS NULL
    RETURNING id
"""

_GROUP_FOLDERS_SQL = """
    SELECT id, source_category_norm FROM mydb.productgroup
     WHERE company_id = $1 AND id = ANY($2::int[]) AND deleted_at IS NULL
"""

_FOLLOW_SQL = """
    UPDATE mydb.productgroup pg
       SET category_id = mydb.live_category_id(a.target),
           category_source = 'import',
           updated_at = now()
      FROM unnest($2::int[], $3::int[]) AS a(id, target)
     WHERE pg.company_id = $1 AND pg.id = a.id AND pg.deleted_at IS NULL
    RETURNING pg.id
"""

_SECTION_SUMMARY_SQL = """
    SELECT pg.source_category_norm,
           pg.category_id,
           count(DISTINCT pg.id) AS groups,
           count(p.id) AS products
      FROM mydb.productgroup pg
      JOIN mydb.products p ON p.group_id = pg.id AND p.deleted_at IS NULL
     WHERE pg.company_id = $1
       AND pg.category_id = ANY($2::int[])
       AND pg.source_category_norm IS NOT NULL
       AND pg.deleted_at IS NULL
     GROUP BY pg.source_category_norm, pg.category_id
     ORDER BY count(p.id) DESC
"""


class CategoryPlacementRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def folder_groups(self, company_id: int, norm: str) -> list[dict]:
        """Живые группы папки: первое название, миниатюра, число товаров, категория и пометка."""
        rows = await self.pool.fetch(_FOLDER_GROUPS_SQL, company_id, norm)
        return [dict(row) for row in rows]

    async def leaf_product_names(self, leaf_ids: list[int]) -> list[dict]:
        """Названия живых товаров в листьях — у всех компаний: из них знание о ветке."""
        rows = await self.pool.fetch(_LEAF_PRODUCT_NAMES_SQL, leaf_ids)
        return [dict(row) for row in rows]

    async def place(self, company_id: int, group_ids: list[int], category_id: int) -> list[int] | None:
        """Положить группы на полку. None — среди них есть чужая или удалённая: не пишем ничего."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                owned = await conn.fetchval(_OWNED_SQL, company_id, group_ids)
                if owned != len(group_ids):
                    return None
                rows = await conn.fetch(_PLACE_SQL, company_id, group_ids, category_id)
                return [row["id"] for row in rows]

    async def group_folders(self, company_id: int, group_ids: list[int]) -> list[dict]:
        rows = await self.pool.fetch(_GROUP_FOLDERS_SQL, company_id, group_ids)
        return [dict(row) for row in rows]

    async def follow(self, company_id: int, assignments: list[tuple[int, int | None]]) -> list[int]:
        """Вернуть группы к папке: цель папки (или без категории) и пометка 'import'."""
        if not assignments:
            return []
        ids = [group_id for group_id, _ in assignments]
        targets = [target for _, target in assignments]
        rows = await self.pool.fetch(_FOLLOW_SQL, company_id, ids, targets)
        return [row["id"] for row in rows]

    async def section_summary(self, company_id: int, section_ids: list[int]) -> list[dict]:
        """Папки компании, чьи товары лежат в разделах (узлах с подкатегориями)."""
        rows = await self.pool.fetch(_SECTION_SUMMARY_SQL, company_id, section_ids)
        return [dict(row) for row in rows]
