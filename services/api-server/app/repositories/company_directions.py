"""Направления компании в комплектации (миграция 236): описание своими словами и теги-категории.

Подбор заявок по направлениям — часть формулы видимости в `repositories/procurement.py`
(`_DIRECTION_MATCH_SQL`); здесь только хранение набора и два счёта для экрана разбора.
"""

import json

import asyncpg

from app.repositories.procurement import (
    _SELLER_CATEGORY_CTE,
    _SELLER_PRODUCTS_SQL,
    _VISIBLE_TEMPLATE,
    REQUEST_FROM_SQL,
    VISIBLE_TO_COMPANY_SQL,
)

# Формула видимости, где «продаёт» — каталог компании $1 или категории $2, которых ещё нет
# в базе: так экран разбора говорит, сколько открытых заявок подойдёт после сохранения.
_PREVIEW_SELLER_SQL = f"""
    (mydb.live_category_id(r.category_id) IS NOT NULL
    AND EXISTS (
        {_SELLER_CATEGORY_CTE}
        SELECT 1
        {_SELLER_PRODUCTS_SQL}
          AND vpg.company_id = $1
        UNION ALL
        SELECT 1 FROM unnest($2::int[]) AS x(category_id)
        WHERE mydb.live_category_id(x.category_id) IN (SELECT id FROM tree UNION SELECT id FROM up)))
"""
_PREVIEW_VISIBLE_SQL = _VISIBLE_TEMPLATE.replace("_SELLER_", _PREVIEW_SELLER_SQL).format(company="$1")


class CompanyDirectionsRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def get(self, company_id: int) -> dict | None:
        """Описание и направления с тегами; None, если компания ещё ничего не сохраняла.

        Тег, чья категория пропала из каталога, не отдаётся: он ничего не подбирает, и
        показывать его как действующий было бы неправдой.
        """
        profile = await self.pool.fetchrow(
            """
            SELECT about_text, service_area, delivery_area, updated_at
            FROM mydb.company_procurement_profiles WHERE company_id = $1
            """,
            company_id,
        )
        if profile is None:
            return None
        rows = await self.pool.fetch(
            """
            SELECT d.id, d.title, d.kind, d.quote,
                   COALESCE(jsonb_agg(jsonb_build_object(
                       'category_id', c.id, 'label', t.label, 'category_name', c.name)
                       ORDER BY t.sort_order, t.category_id) FILTER (WHERE c.id IS NOT NULL), '[]') AS tags
            FROM mydb.company_directions d
            LEFT JOIN mydb.company_direction_tags t ON t.direction_id = d.id
            LEFT JOIN mydb.categories c ON c.id = mydb.live_category_id(t.category_id)
            WHERE d.company_id = $1
            GROUP BY d.id
            ORDER BY d.sort_order, d.id
            """,
            company_id,
        )
        directions = [
            {**dict(r), "tags": json.loads(r["tags"]) if isinstance(r["tags"], str) else r["tags"]} for r in rows
        ]
        return {**dict(profile), "directions": directions}

    async def replace(
        self,
        company_id: int,
        about_text: str,
        service_area: str | None,
        delivery_area: str | None,
        directions: list[dict],
    ) -> None:
        """Набор пишется целиком, как контакты: экран отправляет то, что человек видит."""
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO mydb.company_procurement_profiles (company_id, about_text, service_area, delivery_area)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (company_id) DO UPDATE
                SET about_text = EXCLUDED.about_text, service_area = EXCLUDED.service_area,
                    delivery_area = EXCLUDED.delivery_area, updated_at = now()
                """,
                company_id,
                about_text,
                service_area,
                delivery_area,
            )
            await conn.execute("DELETE FROM mydb.company_directions WHERE company_id = $1", company_id)
            for order, direction in enumerate(directions):
                direction_id = await conn.fetchval(
                    """
                    INSERT INTO mydb.company_directions (company_id, title, kind, quote, sort_order)
                    VALUES ($1, $2, $3, $4, $5) RETURNING id
                    """,
                    company_id,
                    direction["title"],
                    direction["kind"],
                    direction.get("quote"),
                    order,
                )
                tags = direction["tags"]
                if tags:
                    await conn.execute(
                        """
                        INSERT INTO mydb.company_direction_tags (direction_id, category_id, label, sort_order)
                        SELECT $1, t.category_id, t.label, t.ord - 1
                        FROM unnest($2::int[], $3::text[]) WITH ORDINALITY AS t(category_id, label, ord)
                        ON CONFLICT (direction_id, category_id) DO NOTHING
                        """,
                        direction_id,
                        [t["category_id"] for t in tags],
                        [t["label"] for t in tags],
                    )

    async def category_names(self, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        rows = await self.pool.fetch("SELECT id, name FROM mydb.categories WHERE id = ANY($1::int[])", list(ids))
        return {r["id"]: r["name"] for r in rows}

    async def catalog_counts(self, company_id: int, groups: list[list[int]]) -> list[int]:
        """Сколько опубликованных товаров компании лежит в каждой группе категорий с поддеревьями.

        Группа — категории одного направления; товар в двух её категориях считается один раз.
        """
        if not groups:
            return []
        payload = json.dumps([{"i": i, "ids": ids} for i, ids in enumerate(groups)])
        rows = await self.pool.fetch(
            """
            WITH RECURSIVE input AS (
                SELECT (g->>'i')::int AS i, mydb.live_category_id(x::int) AS id
                FROM jsonb_array_elements($2::jsonb) g,
                     jsonb_array_elements_text(g->'ids') x),
            tree(i, id, depth) AS (
                SELECT i, id, 0 FROM input WHERE id IS NOT NULL
                UNION
                SELECT tree.i, c.id, tree.depth + 1
                FROM tree JOIN mydb.categories c ON c.parent_id = tree.id
                WHERE tree.depth < 20)
            SELECT t.i, COUNT(DISTINCT vp.id)::int AS products
            FROM tree t
            JOIN mydb.productgroup vpg ON vpg.category_id = t.id
            JOIN mydb.products vp ON vp.group_id = vpg.id
            WHERE vpg.company_id = $1 AND vpg.deleted_at IS NULL
              AND vp.is_published AND vp.deleted_at IS NULL
            GROUP BY t.i
            """,
            company_id,
            payload,
        )
        counts = {r["i"]: r["products"] for r in rows}
        return [counts.get(i, 0) for i in range(len(groups))]

    async def open_requests_reach(self, company_id: int, category_ids: list[int]) -> tuple[int, int]:
        """`(подойдёт, видно сейчас)`: открытые заявки с категориями `category_ids` вместо
        сохранённых направлений и открытые заявки по формуле как она есть.

        «Подойдёт» не учитывает уже сохранённые направления: экран показывает набор целиком,
        и он заменит их при сохранении.
        """
        row = await self.pool.fetchrow(
            f"""
            SELECT
                (SELECT COUNT(*) {REQUEST_FROM_SQL}
                 WHERE r.status = 'open' AND ({_PREVIEW_VISIBLE_SQL}))::int AS will_see,
                (SELECT COUNT(*) {REQUEST_FROM_SQL}
                 WHERE r.status = 'open' AND ({VISIBLE_TO_COMPANY_SQL.format(company="$1")}))::int AS sees_now
            """,
            company_id,
            category_ids,
        )
        return int(row["will_see"]), int(row["sees_now"])
