"""Слой фильтров (NEC-634): словари, пары поставщика, запись слоя и очереди.

Пишет только `mydb.product_filter_values` и `mydb.filter_parse_queue`;
характеристики товара (карточка) только читает.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

import asyncpg

from app.utils.filter_parse import (
    CompoundRule,
    Dictionaries,
    NameRule,
    Pair,
    Row,
    Target,
    key,
)
from app.utils.filter_title_rules import SOFAS

SON_AND_SOVA_COMPANY_ID = 41

# Наши характеристики фильтров: стоят в наборе какого-либо раздела или на них
# сведено имя поставщика.
_TARGETS_SQL = """
    SELECT a.id, a.name, a.value_type, a.unit
      FROM mydb.attributes a
     WHERE EXISTS (SELECT 1 FROM mydb.category_attributes ca WHERE ca.attribute_id = a.id)
        OR EXISTS (SELECT 1 FROM mydb.attribute_name_mappings m
                    WHERE m.action = 'map' AND m.attribute_id = a.id)
"""

_CANON_SQL = """
    SELECT attribute_id, display_value FROM mydb.attribute_values
     WHERE is_canonical AND attribute_id = ANY($1::int[])
"""

_NAME_RULES_SQL = """
    SELECT raw_key, action, attribute_id, factor, source_unit
      FROM mydb.attribute_name_mappings WHERE action IN ('map', 'keep')
"""

_VALUE_RULES_SQL = """
    SELECT m.attribute_id, m.raw_key, m.action,
           coalesce(array_agg(av.attribute_id ORDER BY ord) FILTER (WHERE av.id IS NOT NULL), '{}') AS aids,
           coalesce(array_agg(av.display_value ORDER BY ord) FILTER (WHERE av.id IS NOT NULL), '{}') AS texts
      FROM mydb.attribute_value_mappings m
      LEFT JOIN LATERAL unnest(m.canonical_value_ids) WITH ORDINALITY AS c(vid, ord) ON true
      LEFT JOIN mydb.attribute_values av ON av.id = c.vid
     GROUP BY m.id, m.attribute_id, m.raw_key, m.action
"""

# Набор раздела с наследованием от предков — как get_filter_config.
_SECTION_TARGETS_SQL = """
    WITH RECURSIVE anc AS (
        SELECT id AS cat, id AS a FROM mydb.categories
        UNION
        SELECT anc.cat, c.parent_id FROM anc JOIN mydb.categories c ON c.id = anc.a
         WHERE c.parent_id IS NOT NULL
    )
    SELECT anc.cat, array_agg(DISTINCT ca.attribute_id) AS ids
      FROM anc JOIN mydb.category_attributes ca ON ca.category_id = anc.a
     GROUP BY anc.cat
"""

# Живые товары компании с категорией и их пары, как их видит карточка.
# Описание нужно только правилу спального места — остальным не тащим.
_PRODUCTS_SQL = """
    SELECT p.id, pg.category_id, p.name, verified.width_mm AS verified_sofa_width_mm,
           CASE WHEN pg.category_id = ANY($3::int[]) THEN p.description END AS description,
           coalesce(
               (SELECT jsonb_agg(jsonb_build_array(a.id, a.name, av.display_value)
                                 ORDER BY pa.sort_order NULLS LAST, av.id)
                  FROM mydb.product_attributes pa
                  JOIN mydb.attribute_values av ON av.id = pa.attribute_value_id
                  JOIN mydb.attributes a ON a.id = av.attribute_id
                 WHERE pa.product_id = p.id),
               '[]'::jsonb) AS pairs
      FROM mydb.products p
      JOIN mydb.productgroup pg ON pg.id = p.group_id
      LEFT JOIN mydb.son_and_sova_verified_sofa_widths verified
             ON verified.group_id = pg.id AND pg.company_id = $4 AND pg.category_id = $5
     WHERE pg.company_id = $1 AND p.deleted_at IS NULL AND pg.category_id IS NOT NULL
       AND ($2::int[] IS NULL OR p.id = ANY($2::int[]))
"""

_CURRENT_SQL = """
    SELECT product_id, attribute_id, value_text, value_num, source_attribute_id, rule
      FROM mydb.product_filter_values WHERE product_id = ANY($1::int[])
"""


@dataclass(frozen=True)
class ProductInput:
    id: int
    category_id: int
    name: str
    description: str | None
    pairs: list[Pair]
    verified_sofa_width_mm: int | None = None


@dataclass(frozen=True)
class QueueItem:
    source_attribute_id: int
    target_attribute_id: int | None
    raw_value: str
    reason: str
    deferred: bool
    products: int
    example_product_ids: list[int]


RowKey = tuple[int, str, Decimal | None, int | None, str]


class FilterLayerRepository:
    @staticmethod
    async def load_dictionaries(conn: asyncpg.Connection) -> Dictionaries:
        target_rows = await conn.fetch(_TARGETS_SQL)
        ids = [r["id"] for r in target_rows]
        canon: dict[int, dict[str, str]] = {}
        for r in await conn.fetch(_CANON_SQL, ids):
            canon.setdefault(r["attribute_id"], {})[key(r["display_value"])] = r["display_value"]
        targets = {
            r["id"]: Target(r["id"], r["name"], r["value_type"], r["unit"], canon.get(r["id"], {}))
            for r in target_rows
        }
        name_rules: dict[str, NameRule] = {}
        keep: set[str] = set()
        for r in await conn.fetch(_NAME_RULES_SQL):
            if r["action"] == "keep":
                keep.add(r["raw_key"])
            elif r["attribute_id"] is not None:
                name_rules[r["raw_key"]] = NameRule(r["attribute_id"], r["factor"] or Decimal(1), r["source_unit"])
        value_rules = {
            (r["attribute_id"], r["raw_key"]): (list(zip(r["aids"], r["texts"], strict=True)), r["action"] == "skip")
            for r in await conn.fetch(_VALUE_RULES_SQL)
        }
        units = {
            (r["company_id"], r["attribute_id"]): r["unit"]
            for r in await conn.fetch("SELECT company_id, attribute_id, unit FROM mydb.company_attribute_units")
        }
        compound = {
            (r["source_attribute_id"], r["company_id"]): CompoundRule(
                list(r["axes"]), r["unit"], r["largest_first"], r["expected_parts"]
            )
            for r in await conn.fetch(
                "SELECT source_attribute_id, company_id, axes, unit, largest_first, expected_parts"
                " FROM mydb.compound_attribute_rules"
            )
        }
        return Dictionaries(
            targets=targets,
            name_rules=name_rules,
            name_keep=frozenset(keep),
            value_rules=value_rules,
            company_units=units,
            compound=compound,
            target_by_key={key(t.name): t.id for t in targets.values()},
        )

    @staticmethod
    async def section_targets(conn: asyncpg.Connection) -> dict[int, set[int]]:
        return {r["cat"]: set(r["ids"]) for r in await conn.fetch(_SECTION_TARGETS_SQL)}

    @staticmethod
    async def company_products(
        conn: asyncpg.Connection,
        company_id: int,
        product_ids: list[int] | None,
        description_categories: Iterable[int],
    ) -> list[ProductInput]:
        import json

        rows = await conn.fetch(
            _PRODUCTS_SQL, company_id, product_ids, list(description_categories),
            SON_AND_SOVA_COMPANY_ID, SOFAS,
        )
        out = []
        for r in rows:
            raw = r["pairs"]
            pairs = json.loads(raw) if isinstance(raw, str) else raw
            out.append(ProductInput(r["id"], r["category_id"], r["name"], r["description"],
                                    [Pair(aid, name, value) for aid, name, value in pairs],
                                    r["verified_sofa_width_mm"]))
        return out

    @staticmethod
    async def current_rows(conn: asyncpg.Connection, product_ids: list[int]) -> dict[int, set[RowKey]]:
        out: dict[int, set[RowKey]] = {}
        for r in await conn.fetch(_CURRENT_SQL, product_ids):
            out.setdefault(r["product_id"], set()).add(
                (r["attribute_id"], r["value_text"], r["value_num"], r["source_attribute_id"], r["rule"])
            )
        return out

    @staticmethod
    async def replace_rows(conn: asyncpg.Connection, product_ids: list[int], rows: list[tuple[int, Row]]) -> None:
        """Строки этих товаров заменяются целиком; прочие товары не трогаются."""
        await conn.execute("DELETE FROM mydb.product_filter_values WHERE product_id = ANY($1::int[])", product_ids)
        if rows:
            await conn.execute(
                """
                INSERT INTO mydb.product_filter_values
                    (product_id, attribute_id, value_text, value_num, source_attribute_id, rule)
                SELECT * FROM unnest($1::int[], $2::int[], $3::text[], $4::numeric[], $5::int[], $6::text[])
                ON CONFLICT DO NOTHING
                """,
                [pid for pid, _ in rows],
                [r.attribute_id for _, r in rows],
                [r.value_text for _, r in rows],
                [r.value_num for _, r in rows],
                [r.source_attribute_id for _, r in rows],
                [r.rule for _, r in rows],
            )

    @staticmethod
    async def replace_queue(conn: asyncpg.Connection, company_id: int, items: list[QueueItem]) -> None:
        await conn.execute("DELETE FROM mydb.filter_parse_queue WHERE company_id = $1", company_id)
        if not items:
            return
        await conn.execute(
            """
            INSERT INTO mydb.filter_parse_queue
                (company_id, source_attribute_id, target_attribute_id, raw_value, reason, deferred,
                 products, example_product_ids)
            SELECT $1, s, t, v, r, d, n, string_to_array(e, ',')::int[]
              FROM unnest($2::int[], $3::int[], $4::text[], $5::text[], $6::bool[], $7::int[], $8::text[])
                   AS x(s, t, v, r, d, n, e)
            ON CONFLICT DO NOTHING
            """,
            company_id,
            [i.source_attribute_id for i in items],
            [i.target_attribute_id for i in items],
            [i.raw_value for i in items],
            [i.reason for i in items],
            [i.deferred for i in items],
            [i.products for i in items],
            [",".join(map(str, i.example_product_ids)) for i in items],
        )

    @staticmethod
    async def companies_with_products(conn: asyncpg.Connection) -> list[int]:
        rows = await conn.fetch(
            """
            SELECT DISTINCT pg.company_id FROM mydb.productgroup pg
              JOIN mydb.products p ON p.group_id = pg.id AND p.deleted_at IS NULL
             WHERE pg.company_id IS NOT NULL AND pg.category_id IS NOT NULL
             ORDER BY 1
            """
        )
        return [r["company_id"] for r in rows]

    @staticmethod
    async def companies_of_products(conn: asyncpg.Connection, product_ids: list[int]) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        for r in await conn.fetch(
            """
            SELECT pg.company_id, p.id FROM mydb.products p JOIN mydb.productgroup pg ON pg.id = p.group_id
             WHERE p.id = ANY($1::int[]) AND pg.company_id IS NOT NULL
            """,
            product_ids,
        ):
            out.setdefault(r["company_id"], []).append(r["id"])
        return out
