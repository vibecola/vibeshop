"""Откат решения по значению (NEC-634): карточка возвращается к словам поставщика.

Решение `map`/`not_value` (`attribute_value_mappings`) перевесило товары с сырого
написания на канон и удалило сырое значение; в записи остались его ключ
(`raw_key`) и товары (`product_ids`). Откат заводит значение заново по ключу и
возвращает его ровно этим товарам: у `map` — на место канонического значения
решения, у `not_value` — просто добавляет. Исходное написание не хранилось:
значение получает ключ с заглавной первой буквой; следующий фид компании
вернёт точное.

Товар, у которого канонического значения решения уже нет (поставщик сменил
значение), не трогается.
"""
from __future__ import annotations

import asyncpg

from app.repositories.attribute_mappings import lock_for_decision

_MAPPING_SQL = """
    SELECT id, attribute_id, raw_key, action, canonical_value_ids, product_ids
      FROM mydb.attribute_value_mappings WHERE id = $1 FOR UPDATE
"""

_RESTORE_VALUE_SQL = """
    WITH ins AS (
        INSERT INTO mydb.attribute_values (attribute_id, display_value, numeric_value)
        SELECT $1, $2, CASE WHEN a.value_type = 'number' THEN mydb.attr_numeric($2) END
          FROM mydb.attributes a WHERE a.id = $1
        ON CONFLICT DO NOTHING
        RETURNING id
    )
    SELECT id FROM ins
    UNION ALL
    SELECT av.id FROM mydb.attribute_values av
     WHERE av.attribute_id = $1 AND mydb.attr_value_key(av.display_value) = mydb.attr_value_key($2)
    LIMIT 1
"""

# $1 — восстановленное значение, $2 — товары решения, $3 — канон решения.
# У `map` связь встаёт на место канонической (порядок и источник сохраняются),
# каноническая снимается; у `not_value` ($3 пуст) — просто добавляется.
_RELINK_SQL = """
    WITH src AS (
        SELECT p.id AS product_id,
               coalesce(min(pa.sort_order), 0) AS sort_order,
               coalesce(min(pa.source), 'import') AS source,
               bool_or(pa.id IS NOT NULL) AS had_canon
          FROM unnest($2::int[]) AS p(id)
          JOIN mydb.products live ON live.id = p.id
          LEFT JOIN mydb.product_attributes pa
            ON pa.product_id = p.id AND pa.attribute_value_id = ANY($3::int[])
         GROUP BY p.id
    ),
    eligible AS (
        SELECT * FROM src WHERE cardinality($3::int[]) = 0 OR had_canon
    ),
    dropped AS (
        DELETE FROM mydb.product_attributes pa
         USING eligible e
         WHERE pa.product_id = e.product_id AND pa.attribute_value_id = ANY($3::int[])
    ),
    added AS (
        INSERT INTO mydb.product_attributes (product_id, attribute_value_id, sort_order, source)
        SELECT e.product_id, $1, e.sort_order, e.source FROM eligible e
        ON CONFLICT (product_id, attribute_value_id) DO NOTHING
    )
    SELECT pg.company_id, e.product_id
      FROM eligible e
      JOIN mydb.products p ON p.id = e.product_id
      JOIN mydb.productgroup pg ON pg.id = p.group_id
     WHERE pg.company_id IS NOT NULL
     ORDER BY e.product_id
"""

_DELETE_MAPPING_SQL = "DELETE FROM mydb.attribute_value_mappings WHERE id = $1"


def _spelling(raw_key: str) -> str:
    return raw_key[:1].upper() + raw_key[1:]


async def undo_value_mapping(conn: asyncpg.Connection, mapping_id: int) -> list[tuple[int, int]]:
    """Откатить решение; вернуть затронутые (company_id, product_id). Нет решения — LookupError."""
    await lock_for_decision(conn)
    m = await conn.fetchrow(_MAPPING_SQL, mapping_id)
    if m is None:
        raise LookupError("Решение не найдено")
    touched: list[tuple[int, int]] = []
    if m["action"] in ("map", "not_value") and m["product_ids"]:
        value_id = await conn.fetchval(_RESTORE_VALUE_SQL, m["attribute_id"], _spelling(m["raw_key"]))
        canon = list(m["canonical_value_ids"] or []) if m["action"] == "map" else []
        rows = await conn.fetch(_RELINK_SQL, value_id, list(m["product_ids"]), canon)
        touched = [(r["company_id"], r["product_id"]) for r in rows]
    await conn.execute(_DELETE_MAPPING_SQL, mapping_id)
    return touched
