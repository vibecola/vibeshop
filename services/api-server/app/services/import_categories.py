"""Присвоение категории товарам папки поставщика.

Сопоставление папки живёт в catalog-importer, товары — здесь. Прокси-ручки
сопоставления (`routers/imports.py`) зовут `assign` после того, как
catalog-importer сохранил ответ: категория ставится (или снимается) сразу, без
повторного импорта. Переиндексация — фоном, по правилам проекта.
"""
from __future__ import annotations

import asyncio

import asyncpg

from app.models.activity import ActivityAction, ActivityEntity
from app.repositories.products import ProductRepository
from app.services.activity import record_user_activity
from app.typesense.sync import resync_product_groups
from app.utils.logging import get_logger

logger = get_logger("services.import_categories")

# asyncio держит на задачу только слабую ссылку — без множества её соберёт GC.
_pending_resyncs: set[asyncio.Task] = set()


class ImportCategoryService:
    def __init__(self, repo: ProductRepository, pool: asyncpg.Pool):
        self.repo = repo
        self.pool = pool

    async def assign(self, company_id: int, norms: list[str], category_id: int | None) -> int:
        group_ids = await self.repo.assign_import_category(company_id, norms, category_id)
        if group_ids:
            task = asyncio.create_task(resync_product_groups(self.pool, group_ids))
            _pending_resyncs.add(task)
            task.add_done_callback(_pending_resyncs.discard)
        logger.info(
            "Категория %s → %d групп компании %s (папок: %d)",
            category_id, len(group_ids), company_id, len(norms),
        )
        # category_id=None — это возврат папки в очередь, то есть снятие
        # категории: единственный путь, которым товар уходит с витрины из-за
        # сопоставления, и именно его потом ищут в журнале.
        await record_user_activity(
            self.pool,
            action=ActivityAction.UPDATED if category_id else ActivityAction.REJECTED,
            entity_type=ActivityEntity.PRODUCT_GROUP,
            company_id=company_id,
            metadata={
                "category_id": category_id,
                "folders": norms[:20],
                "folders_count": len(norms),
                "groups": len(group_ids),
            },
        )
        return len(group_ids)
