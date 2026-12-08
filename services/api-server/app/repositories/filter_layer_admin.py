"""Слой фильтров (NEC-634): чтение для админки и запись словарей.

Словари — те же таблицы соответствий, что у прежней нормализации, но запись
отсюда товаров не трогает: перевешивать нечего, слой пересчитывается сам.
"""
from __future__ import annotations

from decimal import Decimal

import asyncpg

_UPSERT_NAME_RULE_SQL = """
    INSERT INTO mydb.attribute_name_mappings
           (raw_key, raw_name, action, attribute_id, factor, source_unit, decided_by, layer_only)
    VALUES (mydb.attr_value_key($1), $1, $2, $3, $4, $5, $6, true)
    ON CONFLICT (raw_key) DO UPDATE
       SET raw_name = EXCLUDED.raw_name, action = EXCLUDED.action, attribute_id = EXCLUDED.attribute_id,
           factor = EXCLUDED.factor, source_unit = EXCLUDED.source_unit, decided_by = EXCLUDED.decided_by,
           layer_only = true, created_at = now()
     WHERE mydb.attribute_name_mappings.undo IS NULL
    RETURNING id
"""

_UPSERT_VALUE_RULE_SQL = """
    INSERT INTO mydb.attribute_value_mappings
           (attribute_id, raw_key, action, canonical_value_ids, decided_by, layer_only)
    VALUES ($1, mydb.attr_value_key($2), $3, $4::int[], $5, true)
    ON CONFLICT (attribute_id, raw_key) DO UPDATE
       SET action = EXCLUDED.action, canonical_value_ids = EXCLUDED.canonical_value_ids,
           decided_by = EXCLUDED.decided_by, layer_only = true, created_at = now()
     WHERE cardinality(mydb.attribute_value_mappings.product_ids) = 0
    RETURNING id
"""

# Удаляются только правила словаря слоя: прежнее решение снимается своим
# откатом, который возвращает товары.
_DELETE_NAME_RULE_SQL = """
    DELETE FROM mydb.attribute_name_mappings WHERE id = $1 AND layer_only
    RETURNING raw_name, attribute_id
"""

_DELETE_VALUE_RULE_SQL = """
    DELETE FROM mydb.attribute_value_mappings WHERE id = $1 AND layer_only
    RETURNING attribute_id
"""

# Компании, у которых есть товары с характеристикой поставщика этого имени.
_COMPANIES_BY_NAME_SQL = """
    SELECT DISTINCT pg.company_id
      FROM mydb.attributes a
      JOIN mydb.attribute_values av ON av.attribute_id = a.id
      JOIN mydb.product_attributes pa ON pa.attribute_value_id = av.id
      JOIN mydb.products p ON p.id = pa.product_id AND p.deleted_at IS NULL
      JOIN mydb.productgroup pg ON pg.id = p.group_id
     WHERE mydb.attr_value_key(a.name) = mydb.attr_value_key($1) AND pg.company_id IS NOT NULL
"""

# Компании, у которых наша характеристика есть в слое или в очереди.
_COMPANIES_BY_TARGET_SQL = """
    SELECT DISTINCT pg.company_id
      FROM mydb.product_filter_values f
      JOIN mydb.products p ON p.id = f.product_id
      JOIN mydb.productgroup pg ON pg.id = p.group_id
     WHERE f.attribute_id = $1 AND pg.company_id IS NOT NULL
    UNION
    SELECT company_id FROM mydb.filter_parse_queue WHERE target_attribute_id = $1
"""

_COMPANIES_BY_SOURCE_SQL = """
    SELECT DISTINCT pg.company_id
      FROM mydb.attribute_values av
      JOIN mydb.product_attributes pa ON pa.attribute_value_id = av.id
      JOIN mydb.products p ON p.id = pa.product_id AND p.deleted_at IS NULL
      JOIN mydb.productgroup pg ON pg.id = p.group_id
     WHERE av.attribute_id = $1 AND pg.company_id IS NOT NULL
"""

_QUEUE_SQL = """
    SELECT q.company_id, co.name AS company_name, q.source_attribute_id, sa.name AS source_name,
           q.target_attribute_id, ta.name AS target_name, q.raw_value, q.reason, q.deferred,
           q.products, q.example_product_ids
      FROM mydb.filter_parse_queue q
      LEFT JOIN mydb.companies co ON co.id = q.company_id
      LEFT JOIN mydb.attributes sa ON sa.id = q.source_attribute_id
      LEFT JOIN mydb.attributes ta ON ta.id = q.target_attribute_id
     WHERE ($1::int IS NULL OR q.company_id = $1)
       AND ($2::text IS NULL OR q.reason = $2)
       AND ($3::int IS NULL OR q.target_attribute_id = $3)
     ORDER BY q.products DESC, q.company_id, q.source_attribute_id, q.raw_value
     LIMIT $4 OFFSET $5
"""

_COVERAGE_SQL = """
    WITH RECURSIVE anc AS (
        SELECT id AS cat, id AS a FROM mydb.categories
        UNION
        SELECT anc.cat, c.parent_id FROM anc JOIN mydb.categories c ON c.id = anc.a
         WHERE c.parent_id IS NOT NULL
    ),
    live AS (
        SELECT p.id, pg.category_id, pg.company_id
          FROM mydb.products p JOIN mydb.productgroup pg ON pg.id = p.group_id
         WHERE p.deleted_at IS NULL AND p.is_published AND pg.category_id IS NOT NULL
           AND ($1::int IS NULL OR pg.category_id = $1)
    ),
    cats AS (SELECT category_id AS cat, count(*) AS n FROM live GROUP BY 1),
    sets AS (
        SELECT DISTINCT cats.cat, ca.attribute_id
          FROM cats JOIN anc ON anc.cat = cats.cat
          JOIN mydb.category_attributes ca ON ca.category_id = anc.a
    ),
    has AS (
        SELECT live.category_id AS cat, f.attribute_id, count(DISTINCT live.id) AS n
          FROM live JOIN mydb.product_filter_values f ON f.product_id = live.id
         GROUP BY 1, 2
    ),
    -- Очередь хранит число товаров по всей компании, не по разделу: суммируем
    -- строки компаний, у которых в разделе есть товары.
    q AS (
        SELECT lc.category_id AS cat, fq.target_attribute_id AS attribute_id, fq.reason,
               sum(fq.products) AS n
          FROM mydb.filter_parse_queue fq
          JOIN (SELECT DISTINCT category_id, company_id FROM live) lc ON lc.company_id = fq.company_id
         WHERE fq.target_attribute_id IS NOT NULL
         GROUP BY 1, 2, 3
    )
    SELECT cats.cat, c.name AS category_name, cats.n AS products, a.id AS attribute_id, a.name,
           coalesce(has.n, 0) AS with_value,
           coalesce((SELECT jsonb_object_agg(q.reason, q.n) FROM q
                      WHERE q.cat = cats.cat AND q.attribute_id = a.id), '{}'::jsonb) AS queue
      FROM cats
      JOIN mydb.categories c ON c.id = cats.cat
      JOIN sets ON sets.cat = cats.cat
      JOIN mydb.attributes a ON a.id = sets.attribute_id
      LEFT JOIN has ON has.cat = cats.cat AND has.attribute_id = a.id
     ORDER BY cats.n DESC, cats.cat, with_value DESC, a.id
"""


class FilterLayerAdminRepository:
    @staticmethod
    async def upsert_name_rule(conn: asyncpg.Connection, raw_name: str, action: str, attribute_id: int | None,
                               factor: Decimal, source_unit: str | None, decided_by: str) -> int | None:
        """id записи; None — поверх решения с записью для отката (сначала откат)."""
        return await conn.fetchval(_UPSERT_NAME_RULE_SQL, raw_name, action, attribute_id, factor, source_unit,
                                   decided_by)

    @staticmethod
    async def upsert_value_rule(conn: asyncpg.Connection, attribute_id: int, raw_value: str, action: str,
                                canonical_value_ids: list[int], decided_by: str) -> int | None:
        return await conn.fetchval(_UPSERT_VALUE_RULE_SQL, attribute_id, raw_value, action, canonical_value_ids,
                                   decided_by)

    @staticmethod
    async def delete_name_rule(conn: asyncpg.Connection, rule_id: int) -> str | None:
        row = await conn.fetchrow(_DELETE_NAME_RULE_SQL, rule_id)
        return row["raw_name"] if row else None

    @staticmethod
    async def delete_value_rule(conn: asyncpg.Connection, rule_id: int) -> int | None:
        return await conn.fetchval(_DELETE_VALUE_RULE_SQL, rule_id)

    @staticmethod
    async def canonical_count(conn: asyncpg.Connection, value_ids: list[int]) -> int:
        return await conn.fetchval(
            "SELECT count(*) FROM mydb.attribute_values WHERE id = ANY($1::int[]) AND is_canonical", value_ids
        )

    @staticmethod
    async def attribute_exists(conn: asyncpg.Connection, attribute_id: int) -> bool:
        return bool(await conn.fetchval("SELECT EXISTS (SELECT 1 FROM mydb.attributes WHERE id = $1)",
                                        attribute_id))

    @staticmethod
    async def upsert_company_unit(conn: asyncpg.Connection, company_id: int, attribute_id: int, unit: str,
                                  decided_by: str) -> None:
        await conn.execute(
            """
            INSERT INTO mydb.company_attribute_units (company_id, attribute_id, unit, decided_by)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (company_id, attribute_id) DO UPDATE
               SET unit = EXCLUDED.unit, decided_by = EXCLUDED.decided_by, created_at = now()
            """,
            company_id, attribute_id, unit, decided_by,
        )

    @staticmethod
    async def upsert_compound_rule(conn: asyncpg.Connection, source_attribute_id: int, company_id: int | None,
                                   axes: list[int], unit: str | None, largest_first: bool) -> None:
        await conn.execute(
            """
            INSERT INTO mydb.compound_attribute_rules (source_attribute_id, company_id, axes, unit, largest_first)
            VALUES ($1, $2, $3::int[], $4, $5)
            ON CONFLICT (source_attribute_id, company_id) DO UPDATE
               SET axes = EXCLUDED.axes, unit = EXCLUDED.unit, largest_first = EXCLUDED.largest_first
            """,
            source_attribute_id, company_id, axes, unit, largest_first,
        )

    @staticmethod
    async def companies_by_name(conn: asyncpg.Connection, raw_name: str) -> list[int]:
        return [r["company_id"] for r in await conn.fetch(_COMPANIES_BY_NAME_SQL, raw_name)]

    @staticmethod
    async def companies_by_target(conn: asyncpg.Connection, attribute_id: int) -> list[int]:
        return [r["company_id"] for r in await conn.fetch(_COMPANIES_BY_TARGET_SQL, attribute_id)]

    @staticmethod
    async def companies_by_source(conn: asyncpg.Connection, attribute_id: int) -> list[int]:
        return [r["company_id"] for r in await conn.fetch(_COMPANIES_BY_SOURCE_SQL, attribute_id)]

    @staticmethod
    async def queue(conn: asyncpg.Connection, company_id: int | None, reason: str | None,
                    target_attribute_id: int | None, limit: int, offset: int) -> list[dict]:
        rows = await conn.fetch(_QUEUE_SQL, company_id, reason, target_attribute_id, limit, offset)
        return [{**dict(r), "example_product_ids": list(r["example_product_ids"])} for r in rows]

    @staticmethod
    async def coverage(conn: asyncpg.Connection, category_id: int | None) -> list[dict]:
        import json

        sections: dict[int, dict] = {}
        for r in await conn.fetch(_COVERAGE_SQL, category_id):
            s = sections.setdefault(r["cat"], {"category_id": r["cat"], "category_name": r["category_name"],
                                               "products": r["products"], "attributes": []})
            queue = r["queue"]
            s["attributes"].append({"attribute_id": r["attribute_id"], "name": r["name"],
                                    "with_value": r["with_value"],
                                    "queue": json.loads(queue) if isinstance(queue, str) else dict(queue)})
        return list(sections.values())
