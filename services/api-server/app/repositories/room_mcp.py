import asyncpg

_PUBLIC_PRODUCT_FILTER = """
    p.is_published = TRUE
    AND p.deleted_at IS NULL
    AND comp.is_published = TRUE
    AND comp.is_verified = TRUE
    AND c.is_verified = TRUE
"""


class RoomMcpRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def get_catalog_rows(self) -> list[dict]:
        query = f"""
            WITH RECURSIVE visible_categories AS (
                SELECT id, name, parent_id, sort_order
                FROM mydb.categories
                WHERE is_verified = TRUE
            ), descendants AS (
                SELECT id AS ancestor_id, id AS descendant_id
                FROM visible_categories
                UNION ALL
                SELECT d.ancestor_id, c.id
                FROM descendants d
                JOIN visible_categories c ON c.parent_id = d.descendant_id
            ), direct_counts AS (
                SELECT pg.category_id, COUNT(DISTINCT p.id)::int AS product_count
                FROM mydb.products p
                JOIN mydb.productgroup pg ON pg.id = p.group_id
                JOIN mydb.categories c ON c.id = pg.category_id
                JOIN mydb.companies comp ON comp.id = pg.company_id
                WHERE {_PUBLIC_PRODUCT_FILTER}
                GROUP BY pg.category_id
            ), subtree_counts AS (
                SELECT d.ancestor_id,
                       COALESCE(SUM(dc.product_count), 0)::int AS product_count
                FROM descendants d
                LEFT JOIN direct_counts dc ON dc.category_id = d.descendant_id
                GROUP BY d.ancestor_id
            )
            SELECT c.id, c.name, c.parent_id, c.sort_order,
                   COALESCE(dc.product_count, 0)::int AS direct_product_count,
                   COALESCE(sc.product_count, 0)::int AS subtree_product_count
            FROM visible_categories c
            LEFT JOIN direct_counts dc ON dc.category_id = c.id
            LEFT JOIN subtree_counts sc ON sc.ancestor_id = c.id
            ORDER BY c.sort_order, c.id
        """
        return [dict(row) for row in await self.pool.fetch(query)]

    async def get_category_states(self, category_ids: list[int]) -> list[dict]:
        if not category_ids:
            return []
        rows = await self.pool.fetch(
            """
            SELECT id, name, is_verified
            FROM mydb.categories
            WHERE id = ANY($1::int[])
            """,
            category_ids,
        )
        return [dict(row) for row in rows]

    async def get_category_attributes(self, category_id: int) -> list[str]:
        rows = await self.pool.fetch(
            """
            SELECT DISTINCT a.name
            FROM mydb.category_attributes ca
            JOIN mydb.attributes a ON a.id = ca.attribute_id
            WHERE ca.category_id = $1
            ORDER BY a.name
            """,
            category_id,
        )
        return [row["name"] for row in rows]

    async def get_linked_rooms(self, category_ids: list[int]) -> list[dict]:
        if not category_ids:
            return []
        rows = await self.pool.fetch(
            """
            SELECT DISTINCT r.id, r.name, rc.category_id
            FROM mydb.room_categories rc
            JOIN mydb.rooms r ON r.id = rc.room_id
            WHERE rc.category_id = ANY($1::int[])
            ORDER BY r.name, r.id
            """,
            category_ids,
        )
        return [dict(row) for row in rows]

    async def list_category_products(
        self,
        category_id: int,
        *,
        include_descendants: bool,
        limit: int,
        offset: int,
        search: str | None = None,
    ) -> tuple[list[dict], int]:
        cte = """
            WITH RECURSIVE subtree(id) AS (
                SELECT id FROM mydb.categories WHERE id = $1
                UNION ALL
                SELECT child.id
                FROM mydb.categories child
                JOIN subtree parent ON child.parent_id = parent.id
                WHERE $2::boolean
            )
        """
        joins = """
            FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            JOIN mydb.categories c ON c.id = pg.category_id
            JOIN mydb.companies comp ON comp.id = pg.company_id
        """
        where = f"""
            WHERE pg.category_id IN (SELECT id FROM subtree)
              AND {_PUBLIC_PRODUCT_FILTER}
              AND ($3::text IS NULL OR p.name ILIKE '%' || $3 || '%')
        """
        total = await self.pool.fetchval(
            cte + "SELECT COUNT(DISTINCT p.id) " + joins + where,
            category_id,
            include_descendants,
            search,
        )
        rows = await self.pool.fetch(
            cte
            + f"""
            SELECT p.id, p.name, p.brand, p.description, pg.category_id,
                   image.image_url,
                   COALESCE(attrs.attributes, '{{}}'::jsonb) AS attributes
            {joins}
            LEFT JOIN LATERAL (
                SELECT COALESCE(pi.thumbnail_url, pi.image_url) AS image_url
                FROM mydb.product_images pi
                WHERE pi.product_id = p.id
                ORDER BY pi.sort_order ASC NULLS LAST, pi.id
                LIMIT 1
            ) image ON TRUE
            LEFT JOIN LATERAL (
                SELECT jsonb_object_agg(a.name, av.display_value) AS attributes
                FROM mydb.product_attributes pa
                JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
                JOIN mydb.attributes a ON a.id = av.attribute_id
                WHERE pa.product_id = p.id
            ) attrs ON TRUE
            {where}
            ORDER BY pg.category_id, p.id
            LIMIT $4 OFFSET $5
            """,
            category_id,
            include_descendants,
            search,
            limit,
            offset,
        )
        return [dict(row) for row in rows], int(total or 0)

    async def count_effective_products(self, category_ids: list[int]) -> int:
        if not category_ids:
            return 0
        query = f"""
            WITH RECURSIVE subtree(id) AS (
                SELECT id FROM mydb.categories WHERE id = ANY($1::int[])
                UNION
                SELECT c.id
                FROM mydb.categories c
                JOIN subtree s ON c.parent_id = s.id
            )
            SELECT COUNT(DISTINCT p.id)::int
            FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            JOIN mydb.categories c ON c.id = pg.category_id
            JOIN mydb.companies comp ON comp.id = pg.company_id
            WHERE pg.category_id IN (SELECT id FROM subtree)
              AND {_PUBLIC_PRODUCT_FILTER}
        """
        return int(await self.pool.fetchval(query, category_ids) or 0)

    async def get_effective_counts_by_room(self) -> dict[int, int]:
        query = f"""
            WITH RECURSIVE room_subtree AS (
                SELECT rc.room_id, rc.category_id
                FROM mydb.room_categories rc
                UNION
                SELECT rs.room_id, c.id
                FROM room_subtree rs
                JOIN mydb.categories c ON c.parent_id = rs.category_id
            )
            SELECT rs.room_id, COUNT(DISTINCT p.id)::int AS product_count
            FROM room_subtree rs
            JOIN mydb.productgroup pg ON pg.category_id = rs.category_id
            JOIN mydb.products p ON p.group_id = pg.id
            JOIN mydb.categories c ON c.id = pg.category_id
            JOIN mydb.companies comp ON comp.id = pg.company_id
            WHERE {_PUBLIC_PRODUCT_FILTER}
            GROUP BY rs.room_id
        """
        rows = await self.pool.fetch(query)
        return {row["room_id"]: row["product_count"] for row in rows}

    async def get_product_impact(
        self, before_category_ids: list[int], after_category_ids: list[int]
    ) -> dict:
        query = f"""
            WITH RECURSIVE seeds(is_after, category_id) AS (
                SELECT FALSE, unnest($1::int[])
                UNION
                SELECT TRUE, unnest($2::int[])
            ), selected(is_after, category_id) AS (
                SELECT is_after, category_id
                FROM seeds
                UNION
                SELECT selected.is_after, child.id
                FROM selected
                JOIN mydb.categories child ON child.parent_id = selected.category_id
            ), membership AS (
                SELECT p.id,
                       BOOL_OR(NOT selected.is_after) AS was_in_room,
                       BOOL_OR(selected.is_after) AS is_in_room
                FROM selected
                JOIN mydb.productgroup pg ON pg.category_id = selected.category_id
                JOIN mydb.products p ON p.group_id = pg.id
                JOIN mydb.categories c ON c.id = pg.category_id
                JOIN mydb.companies comp ON comp.id = pg.company_id
                WHERE {_PUBLIC_PRODUCT_FILTER}
                GROUP BY p.id
            )
            SELECT COUNT(*) FILTER (WHERE was_in_room)::int AS before,
                   COUNT(*) FILTER (WHERE is_in_room)::int AS after,
                   COUNT(*) FILTER (WHERE is_in_room AND NOT was_in_room)::int AS added,
                   COUNT(*) FILTER (WHERE was_in_room AND NOT is_in_room)::int AS removed
            FROM membership
        """
        row = await self.pool.fetchrow(query, before_category_ids, after_category_ids)
        return {
            "before": int(row["before"] or 0),
            "after": int(row["after"] or 0),
            "added": int(row["added"] or 0),
            "removed": int(row["removed"] or 0),
        }

    async def find_ancestor_conflicts(self, category_ids: list[int]) -> list[dict]:
        if len(category_ids) < 2:
            return []
        rows = await self.pool.fetch(
            """
            WITH RECURSIVE ancestors AS (
                SELECT id AS category_id, parent_id
                FROM mydb.categories
                WHERE id = ANY($1::int[])
                UNION ALL
                SELECT a.category_id, c.parent_id
                FROM ancestors a
                JOIN mydb.categories c ON c.id = a.parent_id
            )
            SELECT DISTINCT a.category_id, c.id AS ancestor_id, c.name AS ancestor_name
            FROM ancestors a
            JOIN mydb.categories c ON c.id = a.parent_id
            WHERE c.id = ANY($1::int[])
            """,
            category_ids,
        )
        return [dict(row) for row in rows]
