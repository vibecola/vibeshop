"""Database access for collection-scoped Typesense synonyms."""
from __future__ import annotations

from typing import Any

import asyncpg

LIST_SQL = """
    SELECT collection, name, value
    FROM mydb.typesense_synonyms
    WHERE collection = $1
    ORDER BY name
"""

GET_SQL = """
    SELECT collection, name, value
    FROM mydb.typesense_synonyms
    WHERE collection = $1 AND name = $2
"""

UPSERT_SQL = """
    INSERT INTO mydb.typesense_synonyms
        (collection, name, value, updated_by, updated_at)
    VALUES ($1, $2, $3, $4, NOW())
    ON CONFLICT (collection, name) DO UPDATE
        SET value = EXCLUDED.value,
            updated_by = EXCLUDED.updated_by,
            updated_at = NOW()
    RETURNING collection, name, value
"""

DELETE_SQL = """
    DELETE FROM mydb.typesense_synonyms
    WHERE collection = $1 AND name = $2
"""


class TypesenseSynonymRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_all(self, collection: str) -> list[dict]:
        rows = await self.pool.fetch(LIST_SQL, collection)
        return [dict(row) for row in rows]

    async def get(self, collection: str, name: str) -> dict | None:
        row = await self.pool.fetchrow(GET_SQL, collection, name)
        return dict(row) if row else None

    async def upsert(
        self,
        collection: str,
        name: str,
        value: dict[str, Any],
        *,
        updated_by: int | None,
    ) -> dict:
        row = await self.pool.fetchrow(
            UPSERT_SQL, collection, name, value, updated_by
        )
        return dict(row)

    async def delete(self, collection: str, name: str) -> bool:
        result = await self.pool.execute(DELETE_SQL, collection, name)
        return result.rsplit(" ", 1)[-1] != "0"
