"""Переименование и перевес категории обязаны обновить документы её товаров.

Имя категории, её предки и комнаты лежат в документе каждого товара поддерева
(category_name, category_ids, room_ids). Ресинк одного документа каталога их не
трогает: перевешенная категория не находилась бы фильтром по новому родителю, а
по старому — находилась, и в поиске оставалось бы старое имя.
"""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models import CategoryUpdate
from app.services.categories import CategoryService


@pytest.fixture
def stubs(monkeypatch):
    resync = AsyncMock()
    monkeypatch.setattr("app.services.categories.resync_room_category_products", resync)
    monkeypatch.setattr("app.services.categories.upsert_catalog_item", AsyncMock())
    monkeypatch.setattr(
        "app.services.categories.category_to_doc", lambda d: {"id": f"cat_{d['id']}"}
    )
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.update = AsyncMock(return_value={"id": 105, "name": "Краски", "parent_id": 25})
    return CategoryService(repo, AsyncMock()), repo, resync


@pytest.mark.asyncio
@pytest.mark.parametrize("patch_", [{"name": "Краски"}, {"parent_id": 23}])
async def test_rename_or_move_resyncs_subtree_products(stubs, patch_):
    service, repo, resync = stubs

    await service.update_category(105, CategoryUpdate(**patch_))
    await asyncio.sleep(0)

    resync.assert_awaited_once_with(repo.pool, [105])


@pytest.mark.asyncio
async def test_sort_order_alone_leaves_products_alone(stubs):
    """Порядок в документ товара не входит — переливать поддерево незачем."""
    service, _, resync = stubs

    await service.update_category(105, CategoryUpdate(sort_order=3))
    await asyncio.sleep(0)

    resync.assert_not_called()


@pytest.mark.asyncio
async def test_missing_category_resyncs_nothing(stubs):
    service, repo, resync = stubs
    repo.update = AsyncMock(return_value=None)

    await service.update_category(999, CategoryUpdate(name="Краски"))
    await asyncio.sleep(0)

    resync.assert_not_called()
