"""Репозиторий поиска — доступ к данным атрибутов для Typesense."""
import asyncpg

_ATTR_KEYS_QUERY = "SELECT name FROM mydb.attributes ORDER BY name"


class SearchRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def get_distinct_attr_keys(self) -> list[str]:
        """Возвращает имена всех атрибутов из справочника."""
        rows = await self.pool.fetch(_ATTR_KEYS_QUERY)
        return [row["name"] for row in rows]
