"""Репозиторий пресетов поиска. Чистый доступ к mydb.search_presets.

Про Typesense не знает — зеркалирование держит сервис. value — jsonb; asyncpg
сериализует dict сам (кодек зарегистрирован в app/database.py init_db), поэтому
здесь никаких json.dumps.
"""
from __future__ import annotations

from typing import Any

import asyncpg

LIST_ALL_SQL = """
    SELECT name, value
    FROM mydb.search_presets
    ORDER BY name
"""

GET_SQL = """
    SELECT name, value
    FROM mydb.search_presets
    WHERE name = $1
"""

UPSERT_SQL = """
    INSERT INTO mydb.search_presets (name, value, updated_by, updated_at)
    VALUES ($1, $2, $3, NOW())
    ON CONFLICT (name) DO UPDATE
        SET value = EXCLUDED.value,
            updated_by = EXCLUDED.updated_by,
            updated_at = NOW()
    RETURNING name, value
"""

DELETE_SQL = """
    DELETE FROM mydb.search_presets
    WHERE name = $1
"""


class SearchPresetRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_all(self) -> list[dict]:
        rows = await self.pool.fetch(LIST_ALL_SQL)
        return [dict(r) for r in rows]

    async def get(self, name: str) -> dict | None:
        row = await self.pool.fetchrow(GET_SQL, name)
        return dict(row) if row else None

    async def upsert(
        self, name: str, value: dict[str, Any], *, updated_by: int | None
    ) -> dict:
        row = await self.pool.fetchrow(UPSERT_SQL, name, value, updated_by)
        return dict(row)

    async def delete(self, name: str) -> bool:
        """True если строка была удалена, False если её не было."""
        result = await self.pool.execute(DELETE_SQL, name)
        # asyncpg возвращает "DELETE <n>"
        return result.rsplit(" ", 1)[-1] != "0"
