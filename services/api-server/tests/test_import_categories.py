"""Присвоение категории по папке поставщика (services/import_categories.py)."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytestmark = pytest.mark.asyncio


async def test_assign_updates_only_this_company_and_these_folders():
    from app.repositories.products import ProductRepository

    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{"id": 3}, {"id": 4}])
    ids = await ProductRepository(pool).assign_import_category(22, ["паркет", "паркет"], 49)

    assert ids == [3, 4]
    query, *args = pool.fetch.await_args.args
    assert "company_id = $1" in query
    assert "source_category_norm = ANY($2::text[])" in query
    assert "deleted_at IS NULL" in query
    assert args == [22, ["паркет"], 49]


async def test_assign_skips_query_when_no_folders():
    from app.repositories.products import ProductRepository

    pool = MagicMock()
    pool.fetch = AsyncMock()
    assert await ProductRepository(pool).assign_import_category(22, [], 49) == []
    pool.fetch.assert_not_awaited()


async def test_assign_leaves_manual_categories_alone():
    """Возврат папки в очередь и смена её цели не трогают разложенное руками."""
    from app.repositories.products import ProductRepository

    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    await ProductRepository(pool).assign_import_category(22, ["декор"], 8)

    query = " ".join(pool.fetch.await_args.args[0].split())
    assert "AND (category_source = 'import' OR category_id IS NULL)" in query
    assert "SET category_id = $3, category_source = 'import'" in query


async def test_service_resyncs_touched_groups_in_background():
    from app.services.import_categories import ImportCategoryService

    repo = MagicMock()
    repo.assign_import_category = AsyncMock(return_value=[3, 4])
    pool = MagicMock()
    with patch("app.services.import_categories.resync_product_groups", new=AsyncMock()) as resync:
        count = await ImportCategoryService(repo, pool).assign(22, ["паркет"], None)
        import asyncio
        await asyncio.sleep(0)

    assert count == 2
    repo.assign_import_category.assert_awaited_once_with(22, ["паркет"], None)
    resync.assert_awaited_once_with(pool, [3, 4])


async def test_service_does_not_resync_when_nothing_matched():
    from app.services.import_categories import ImportCategoryService

    repo = MagicMock()
    repo.assign_import_category = AsyncMock(return_value=[])
    with patch("app.services.import_categories.resync_product_groups", new=AsyncMock()) as resync:
        assert await ImportCategoryService(repo, MagicMock()).assign(22, ["x"], 49) == 0
    resync.assert_not_awaited()


async def test_resync_product_groups_keeps_going_after_a_failed_chunk():
    """Сбой первой пачки групп не оставляет остальные со старой категорией."""
    from app.typesense import sync

    group_ids = list(range(1, sync._GROUP_CHUNK + 2))  # две пачки: 500 + 1
    fetch = AsyncMock(side_effect=[[{"id": 1}], [{"id": 2}]])
    pool = MagicMock()

    async def fetch_rows(_pool, query, *args):
        return await fetch(query, *args)
    import_ = MagicMock(side_effect=[RuntimeError("typesense down"), [{"success": True}]])
    client = MagicMock()
    client.collections = {"products": MagicMock(documents=MagicMock(import_=import_))}

    with (
        patch.object(sync, "get_typesense_bulk_client", return_value=client),
        patch.object(sync, "product_to_doc", side_effect=lambda r: {"id": str(r["id"])}),
        patch.object(sync, "_fetch_product_rows", new=fetch_rows),
    ):
        await sync.resync_product_groups(pool, group_ids)

    assert fetch.await_count == 2
    assert fetch.await_args_list[1].args[1] == [sync._GROUP_CHUNK + 1]
    assert import_.call_count == 2
    assert import_.call_args_list[1].args[0] == [{"id": "2"}]
