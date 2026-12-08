"""Переключатель слоя фильтров (`mydb.filter_layer_settings`, NEC-634).

Включён — индекс берёт поля фильтров из слоя, запись не сводит имена и
значения, решения словаря не трогают товары. Нет строки или таблицы —
выключен: молчание не должно включать новое поведение.

Читается на каждой пачке индексации и каждой записи характеристик, поэтому
кэшируется в процессе на минуту; ручка переключения сбрасывает кэш сама.
"""
from __future__ import annotations

import logging
import time

import asyncpg

logger = logging.getLogger(__name__)

_TTL_SECONDS = 60.0
_cache: tuple[float, bool] | None = None


def reset_cache() -> None:
    global _cache
    _cache = None


async def layer_enabled(pool: asyncpg.Pool | asyncpg.Connection) -> bool:
    global _cache
    now = time.monotonic()
    if _cache is not None and now - _cache[0] < _TTL_SECONDS:
        return _cache[1]
    try:
        value = await pool.fetchval("SELECT enabled FROM mydb.filter_layer_settings WHERE id")
    except (asyncpg.UndefinedTableError, OSError, asyncpg.PostgresError) as e:
        logger.warning("Переключатель слоя фильтров не прочитан, считаю выключенным: %s", e)
        value = False
    enabled = bool(value)
    _cache = (now, enabled)
    return enabled


async def set_layer_enabled(conn: asyncpg.Connection, enabled: bool) -> bool:
    previous = await conn.fetchval("SELECT enabled FROM mydb.filter_layer_settings WHERE id")
    await conn.execute(
        """
        INSERT INTO mydb.filter_layer_settings (id, enabled) VALUES (true, $1)
        ON CONFLICT (id) DO UPDATE SET enabled = EXCLUDED.enabled
        """,
        enabled,
    )
    reset_cache()
    return bool(previous)


async def overridden_product_ids(pool: asyncpg.Pool, product_ids: list[int]) -> list[int]:
    rows = await pool.fetch(
        """
        SELECT p.id
        FROM mydb.products p
        JOIN mydb.productgroup pg ON pg.id = p.group_id
        WHERE p.id = ANY($1::int[])
          AND EXISTS (
              SELECT 1 FROM mydb.category_filter_layer_overrides o
              WHERE o.category_id = pg.category_id
          )
        ORDER BY p.id
        """,
        product_ids,
    )
    return [row["id"] for row in rows]
