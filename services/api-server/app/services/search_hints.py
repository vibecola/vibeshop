"""Значения только для поиска (NEC-627): запись прохода и его откат.

Правило Руслана (2026-11-08): в характеристиках товара — только то, что указал
производитель; если наш разбор ошибся, пострадать может максимум поиск. Поэтому
сервис пишет не в product_attributes, а в mydb.product_search_hints, и после
записи переиндексирует затронутые товары — значения появляются в фильтрах
f_*/fn_* и больше нигде.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict

import asyncpg

from app.models.search_hints import SearchHintsReplace
from app.repositories.search_hints import SearchHintsRepository
from app.typesense.sync import reindex_company_product_ids
from app.utils.logging import get_logger

logger = get_logger("services.search_hints")

# asyncio держит на задачи только слабые ссылки.
_background: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)


async def drain_background() -> None:
    """Дождаться фоновых переиндексаций — для тестов."""
    while _background:
        await asyncio.gather(*list(_background), return_exceptions=True)


class SearchHintsService:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def replace(self, body: SearchHintsReplace) -> dict:
        async with self.pool.acquire() as conn:
            written, skipped, removed, touched = await SearchHintsRepository.replace(
                conn, body.origin, body.items, body.product_ids
            )
        self._reindex(touched)
        logger.info(
            "Значения для поиска, проход %s: записано %d, пропущено %d, снято %d, товаров %d",
            body.origin, written, skipped, removed, len(touched),
        )
        return {"written": written, "skipped": skipped, "removed": removed, "products": len(touched)}

    async def delete_origin(self, origin: str) -> dict:
        async with self.pool.acquire() as conn:
            removed, touched = await SearchHintsRepository.delete_origin(conn, origin)
        self._reindex(touched)
        logger.info("Значения для поиска: проход %s снят, %d значений, товаров %d", origin, removed, len(touched))
        return {"written": 0, "skipped": 0, "removed": removed, "products": len(touched)}

    async def origins(self) -> list[dict]:
        async with self.pool.acquire() as conn:
            return await SearchHintsRepository.origins(conn)

    def _reindex(self, touched: list[tuple[int, int]]) -> None:
        # Fire-and-forget, как все синки Typesense: переиндексация по компаниям
        # тем же путём, что решения по характеристикам.
        by_company: dict[int, list[int]] = defaultdict(list)
        for company_id, product_id in touched:
            by_company[company_id].append(product_id)
        for company_id, product_ids in by_company.items():
            _spawn(reindex_company_product_ids(self.pool, company_id, product_ids))
