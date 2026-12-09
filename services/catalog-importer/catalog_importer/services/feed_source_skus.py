"""Наборы SKU по источникам фидов.

Нужны для delete_missing: удалять «пропавшие» товары можно только зная весь
каталог компании, а он у компании с несколькими фидами размазан по источникам.
Каждый успешный apply фида перезаписывает свой набор (`replace`), а финализация
берёт объединение по компании (`list_for_company`) — поэтому фиды могут
синхронизироваться в разное время и не удаляют товары друг друга.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

import asyncpg


async def replace(
    pool: asyncpg.Pool,
    feed_source_id: UUID,
    skus: Iterable[str],
) -> int:
    """Заменяет набор SKU источника на переданный. Возвращает размер набора."""
    unique = list(dict.fromkeys(sku for sku in skus if sku))
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(
            "DELETE FROM catalog_import.feed_source_skus WHERE feed_source_id = $1",
            feed_source_id,
        )
        if unique:
            await conn.execute(
                """
                INSERT INTO catalog_import.feed_source_skus (feed_source_id, sku)
                SELECT $1, unnest($2::text[])
                ON CONFLICT DO NOTHING
                """,
                feed_source_id,
                unique,
            )
    return len(unique)


async def list_for_company(
    pool: asyncpg.Pool,
    company_id: int,
    *,
    extra: Iterable[str] = (),
) -> list[str]:
    """Объединение наборов всех источников компании плюс `extra`.

    `extra` — SKU текущего импорта: набор источника пишется до финализации, но
    передаём явно, чтобы результат не зависел от порядка операций. Отключённые
    (enabled=false) источники учитываются: их товары существуют в каталоге, и
    выключенное расписание — не повод их удалять.
    """
    rows = await pool.fetch(
        """
        SELECT DISTINCT s.sku
          FROM catalog_import.feed_source_skus s
          JOIN catalog_import.feed_sources f ON f.id = s.feed_source_id
         WHERE f.company_id = $1
        """,
        company_id,
    )
    return list(dict.fromkeys([*(row["sku"] for row in rows), *(sku for sku in extra if sku)]))


async def sources_without_set(
    pool: asyncpg.Pool,
    company_id: int,
    *,
    exclude: UUID | None = None,
) -> list[str]:
    """Источники компании, у которых набор SKU не сохранён. Вернёт их названия.

    Объединение годится для удаления ровно настолько, насколько полон худший из
    наборов: `list_for_company` складывает СОХРАНЁННЫЕ наборы, поэтому источник
    с пустым набором не защищает свои товары ничем — их удалит финализация
    ЛЮБОГО соседнего фида, отработавшего чисто.

    Набор пуст в двух ситуациях, и обе реальны: фид ещё ни разу не
    синхронизировался успешно (создан только что, или падает на скачивании и
    разборе), и фид, который упал до apply — тогда `replace` не вызывался вовсе.

    `exclude` — текущий источник: его свежий набор передаётся в finalize
    отдельным `extra`, так что собственная пустота ему не мешает.
    """
    rows = await pool.fetch(
        """
        SELECT f.id, f.title, f.url
          FROM catalog_import.feed_sources f
         WHERE f.company_id = $1
           AND ($2::uuid IS NULL OR f.id <> $2)
           AND NOT EXISTS (
               SELECT 1 FROM catalog_import.feed_source_skus s
                WHERE s.feed_source_id = f.id
           )
        """,
        company_id,
        exclude,
    )
    return [row["title"] or row["url"] for row in rows]
