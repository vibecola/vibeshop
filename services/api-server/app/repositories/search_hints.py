"""mydb.product_search_hints (NEC-627) — запись и снятие проходов.

Читает таблицу только индексатор (typesense/sync._SEARCH_ATTRIBUTES_SQL); здесь —
запись. Каждая операция возвращает затронутые (company_id, product_id), чтобы
сервис переиндексировал их документы.
"""
from __future__ import annotations

import asyncpg

from app.models.search_hints import SearchHint

# Пишется только то, что индексатор сможет показать: живой товар, существующая
# характеристика, у числовой — разбираемое число (иначе в fn_* оно не попадёт,
# а в f_* без fn_* «от–до» его не увидит).
_VALID_SQL = """
    SELECT DISTINCT i.product_id, i.attribute_id, i.value_text
    FROM unnest($1::int[], $2::int[], $3::text[]) AS i(product_id, attribute_id, value_text)
    JOIN mydb.products p ON p.id = i.product_id AND p.deleted_at IS NULL
    JOIN mydb.attributes a ON a.id = i.attribute_id
    WHERE a.value_type <> 'number' OR mydb.attr_numeric(i.value_text) IS NOT NULL
"""

# Замена — разницей, а не «удалить всё и вставить заново»: повторный проход по
# тем же товарам ничего не трогает и никого не переиндексирует. Иначе ежедневный
# повтор цвета Арлайта гонял бы через Typesense 15 тысяч неизменившихся товаров.
_REMOVE_STALE_SQL = """
    DELETE FROM mydb.product_search_hints h
    WHERE h.origin = $1 AND h.product_id = ANY($2::int[])
      AND NOT EXISTS (
          SELECT 1 FROM unnest($3::int[], $4::int[], $5::text[]) AS v(product_id, attribute_id, value_text)
          WHERE v.product_id = h.product_id AND v.attribute_id = h.attribute_id AND v.value_text = h.value_text
      )
    RETURNING h.product_id
"""

_INSERT_SQL = """
    INSERT INTO mydb.product_search_hints (product_id, attribute_id, value_text, origin)
    SELECT v.product_id, v.attribute_id, v.value_text, $1
    FROM unnest($2::int[], $3::int[], $4::text[]) AS v(product_id, attribute_id, value_text)
    ON CONFLICT DO NOTHING
    RETURNING product_id
"""

_COMPANIES_SQL = """
    SELECT pg.company_id, p.id
    FROM mydb.products p
    JOIN mydb.productgroup pg ON pg.id = p.group_id
    WHERE p.id = ANY($1::int[]) AND pg.company_id IS NOT NULL
"""


class SearchHintsRepository:
    @staticmethod
    async def replace(
        conn: asyncpg.Connection, origin: str, items: list[SearchHint], product_ids: list[int]
    ) -> tuple[int, int, int, list[tuple[int, int]]]:
        """(записано, пропущено, снято, затронутые (company_id, product_id))."""
        scope = sorted({*product_ids, *(i.product_id for i in items)})
        distinct_items = len({(i.product_id, i.attribute_id, i.value) for i in items})
        async with conn.transaction():
            valid = await conn.fetch(
                _VALID_SQL,
                [i.product_id for i in items],
                [i.attribute_id for i in items],
                [i.value for i in items],
            ) if items else []
            cols = (
                [r["product_id"] for r in valid],
                [r["attribute_id"] for r in valid],
                [r["value_text"] for r in valid],
            )
            removed_ids = await conn.fetch(_REMOVE_STALE_SQL, origin, scope, *cols)
            written_ids = await conn.fetch(_INSERT_SQL, origin, *cols) if valid else []
        touched_ids = {r["product_id"] for r in removed_ids} | {r["product_id"] for r in written_ids}
        touched = await SearchHintsRepository._companies(conn, touched_ids)
        return len(written_ids), distinct_items - len(valid), len(removed_ids), touched

    @staticmethod
    async def delete_origin(conn: asyncpg.Connection, origin: str) -> tuple[int, list[tuple[int, int]]]:
        rows = await conn.fetch(
            "DELETE FROM mydb.product_search_hints WHERE origin = $1 RETURNING product_id", origin
        )
        touched = await SearchHintsRepository._companies(conn, {r["product_id"] for r in rows})
        return len(rows), touched

    @staticmethod
    async def origins(conn: asyncpg.Connection) -> list[dict]:
        rows = await conn.fetch(
            """
            SELECT origin, count(*) AS hints, count(DISTINCT product_id) AS products,
                   max(created_at) AS last_written_at
            FROM mydb.product_search_hints
            GROUP BY origin
            ORDER BY origin
            """
        )
        return [
            {**dict(r), "last_written_at": r["last_written_at"].isoformat()}
            for r in rows
        ]

    @staticmethod
    async def _companies(conn: asyncpg.Connection, product_ids: set[int]) -> list[tuple[int, int]]:
        if not product_ids:
            return []
        rows = await conn.fetch(_COMPANIES_SQL, sorted(product_ids))
        return [(r["company_id"], r["id"]) for r in rows]
