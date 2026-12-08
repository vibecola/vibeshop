"""Database access for global Typesense stopword sets."""
from __future__ import annotations

from typing import Any

import asyncpg

LIST_SQL = """
    SELECT name, value, typesense_value
    FROM mydb.typesense_stopwords
    ORDER BY name
"""

GET_SQL = """
    SELECT name, value, typesense_value
    FROM mydb.typesense_stopwords
    WHERE name = $1
"""

UPSERT_SQL = """
    INSERT INTO mydb.typesense_stopwords
        (name, value, typesense_value, updated_by, updated_at)
    VALUES ($1, $2, $3, $4, NOW())
    ON CONFLICT (name) DO UPDATE
        SET value = EXCLUDED.value,
            typesense_value = EXCLUDED.typesense_value,
            updated_by = EXCLUDED.updated_by,
            updated_at = NOW()
    RETURNING name, value, typesense_value
"""

MARK_SYNCED_SQL = """
    UPDATE mydb.typesense_stopwords
    SET typesense_value = $3,
        updated_at = NOW()
    WHERE name = $1 AND value = $2
    RETURNING name
"""

DELETE_SQL = """
    DELETE FROM mydb.typesense_stopwords
    WHERE name = $1
"""


class TypesenseStopwordRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_all(self) -> list[dict]:
        rows = await self.pool.fetch(LIST_SQL)
        return [dict(row) for row in rows]

    async def get(self, name: str) -> dict | None:
        row = await self.pool.fetchrow(GET_SQL, name)
        return dict(row) if row else None

    async def upsert(
        self,
        name: str,
        value: dict[str, Any],
        *,
        updated_by: int | None,
        typesense_value: dict[str, Any] | None = None,
    ) -> dict:
        row = await self.pool.fetchrow(
            UPSERT_SQL, name, value, typesense_value, updated_by
        )
        return dict(row)

    async def mark_synced(
        self,
        name: str,
        value: dict[str, Any],
        typesense_value: dict[str, Any],
    ) -> bool:
        row = await self.pool.fetchrow(
            MARK_SYNCED_SQL, name, value, typesense_value
        )
        return row is not None

    async def delete(self, name: str) -> bool:
        result = await self.pool.execute(DELETE_SQL, name)
        return result.rsplit(" ", 1)[-1] != "0"
